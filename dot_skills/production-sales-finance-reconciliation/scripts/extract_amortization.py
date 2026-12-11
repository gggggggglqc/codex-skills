"""Extract amortization cards, strategies and ledger evidence for one month."""

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from extract_fixed_assets import checked_period, month_bounds
from reconciliation_db import connect

CARD_FILTER = 'c.account_set=%s AND c.org_code=%s AND c.account_book_code=%s'
PERIOD_SQL = """
    SELECT account_set, org_code, account_book_code, fiscal_period, business_date_start,
           business_date_end, close_account_status, close_time
    FROM fms_bill.term_end_close
    WHERE account_set=%s AND org_code=%s AND account_book_code=%s AND business_date_start=%s
"""
CARD_SQL = {
    'cards': f"""
        SELECT c.id, c.amortize_card_code, c.amortize_card_name, c.wait_amortize_amount,
               c.amortize_amount, c.no_amortize_amount, c.card_status, c.share_rule_id,
               c.create_time, c.update_time, c.accounting_dimension
        FROM fms_bill.amortize_card c WHERE {CARD_FILTER} ORDER BY c.id
    """,
    'details': f"""
        SELECT d.id, d.amortize_card_code, d.fiscal_period, d.amortize_amount, d.amortize_status,
               d.voucher_id, d.voucher_no, d.accounting_dimension, d.amortize_time, d.fail_reason
        FROM fms_bill.amortize_card_detail d
        WHERE EXISTS (SELECT 1 FROM fms_bill.amortize_card c
                      WHERE c.amortize_card_code=d.amortize_card_code AND {CARD_FILTER})
        ORDER BY d.amortize_card_code,d.fiscal_period,d.id
    """,
    'rules': f"""
        SELECT r.share_rule_id, r.share_rule_name, r.share_rule_status
        FROM fms_support.voucher_share_rule r
        WHERE r.account_set=%s AND EXISTS (
            SELECT 1 FROM fms_bill.amortize_card c
            WHERE c.share_rule_id=r.share_rule_id AND {CARD_FILTER}
        ) ORDER BY r.id
    """,
    'configs': f"""
        SELECT d.id, d.share_rule_id, d.wait_share_subject_code, d.wait_share_accounting_dimension,
               d.wait_share_accounting_dimension_source
        FROM fms_support.voucher_share_rule_detail d
        WHERE EXISTS (SELECT 1 FROM fms_support.voucher_share_rule r
                      WHERE r.share_rule_id=d.share_rule_id AND r.account_set=%s)
          AND EXISTS (SELECT 1 FROM fms_bill.amortize_card c
                      WHERE c.share_rule_id=d.share_rule_id AND {CARD_FILTER})
        ORDER BY d.id
    """,
}
BALANCE_SQL = """
    SELECT balance_id, subject_code, accounting_dimension,
           term_start_standard_currency_balance_debit start_debit,
           term_start_standard_currency_balance_credit start_credit,
           term_end_standard_currency_balance_debit end_debit,
           term_end_standard_currency_balance_credit end_credit,
           current_term_debit_standard_currency_amount current_debit,
           current_term_credit_standard_currency_amount current_credit
    FROM fms_bill.term_start_balance
    WHERE account_set=%s AND org_code=%s AND account_book_code=%s
      AND fiscal_period=%s AND currency_code=%s AND subject_code IN ({placeholders})
    ORDER BY subject_code,accounting_dimension,balance_id
"""
VOUCHER_SQL = """
    SELECT v.voucher_id, v.business_date, v.voucher_status, v.voucher_no, v.resource_no,
           d.voucher_detail_id, d.subject_code, d.accounting_dimension, d.currency_code,
           d.debit_standard_currency_amount debit, d.credit_standard_currency_amount credit, d.resume
    FROM fms_bill.voucher v JOIN fms_bill.voucher_detail d ON d.voucher_id=v.voucher_id
    WHERE v.account_set=%s AND v.org_code=%s AND v.account_book_code=%s
      AND v.fiscal_period=%s AND v.standard_currency_code=%s AND v.voucher_status IN (0,1,2,3)
      AND d.subject_code IN ({placeholders})
    ORDER BY v.voucher_id,d.id
"""


def load_special(path):
    special = {}
    if path is None:
        return special
    for mode, cards in json.loads(path.read_text(encoding='utf-8')).items():
        if mode not in ('patent', 'net_balance'):
            raise ValueError(f'未知特殊摊销方式 {mode}')
        for code, mapping in cards.items():
            gross, accumulated = mapping['original_subject'], mapping['accumulated_subject']
            if code in special or not gross or not accumulated or gross == accumulated:
                raise ValueError(f'特殊卡片号重复或科目配置无效 {code}')
            special[code] = dict(mode=mode, original_subject=gross, accumulated_subject=accumulated,
                                 check_prior_basis=bool(mapping.get('check_prior_basis', False)))
    return special


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--month', required=True, help='自然月 YYYY-MM')
    parser.add_argument('--account-set', required=True, type=int)
    parser.add_argument('--org', required=True)
    parser.add_argument('--book', required=True)
    parser.add_argument('--currency', default='CNY')
    parser.add_argument('--fiscal-period', help='预期会计期间，实际期间取自账期表')
    parser.add_argument('--subject', action='append', default=[], help='额外核对的普通待摊末级科目，可重复指定')
    parser.add_argument('--special', type=Path, help='本地专利和净额建卡映射 JSON')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--read-timeout', default=120, type=int)
    args = parser.parse_args(argv)
    special = load_special(args.special)
    month_start, next_month_start = month_bounds(args.month)
    org_scope = args.account_set, args.org, args.book
    with connect(read_timeout=args.read_timeout, database='fms_bill') as connection:
        with connection.cursor() as cursor:
            cursor.execute(PERIOD_SQL, org_scope + (month_start,))
            period = checked_period(cursor.fetchall(), month_start, next_month_start, args.fiscal_period)
            results = {}
            for name, statement in CARD_SQL.items():
                params = (args.account_set,) + org_scope if name in ('rules', 'configs') else org_scope
                cursor.execute(statement, params)
                results[name] = cursor.fetchall()

            subjects = set(args.subject)
            subjects.update(config['wait_share_subject_code'] for config in results['configs'] if config['wait_share_subject_code'])
            for mapping in special.values():
                subjects.update((mapping['original_subject'], mapping['accumulated_subject']))
            if not subjects:
                raise ValueError('未找到待摊科目，请传入 --subject 或核实卡片策略')

            placeholders = ','.join(['%s'] * len(subjects))
            params = org_scope + (period['fiscal_period'], args.currency) + tuple(sorted(subjects))
            for name, statement in (('balances', BALANCE_SQL), ('vouchers', VOUCHER_SQL)):
                cursor.execute(statement.format(placeholders=placeholders), params)
                results[name] = cursor.fetchall()
            cursor.execute('SELECT subject_code,subject_full_name,is_last_level FROM fms_support.subject WHERE account_set=%s', (args.account_set,))
            results['subjects'] = cursor.fetchall()
            cursor.execute('SELECT id,department FROM oms_business.structure')
            results['departments'] = cursor.fetchall()
            cursor.execute('SELECT auxiliary_material_code,auxiliary_material_name,accounting_dimension_type FROM fms_support.auxiliary_material')
            results['auxiliary'] = cursor.fetchall()

    scope = dict(account_set=args.account_set, org_code=args.org, account_book_code=args.book,
                 currency=args.currency, month=args.month, fiscal_period=period['fiscal_period'],
                 extra_subjects=sorted(set(args.subject)))
    payload = dict(queried_at=datetime.now(timezone(timedelta(hours=8))).isoformat(),
                   period=period, scope=scope, special=special, results=results)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str) + '\n', encoding='utf-8')
    print(json.dumps({name: len(rows) for name, rows in results.items()}, ensure_ascii=False))


if __name__ == '__main__':
    main()

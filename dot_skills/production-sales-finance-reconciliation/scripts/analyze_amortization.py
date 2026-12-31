"""Reconcile extracted amortization balances at full accounting dimension."""

import argparse
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path

from extract_fixed_assets import checked_period, month_bounds

ZERO = Decimal(0)
CENT = Decimal('0.01')


def amount(value):
    if value is None or value == '':
        raise ValueError('金额缺失')
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError('金额非法')
    return result


def balanced(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP) == 0


def difference(left, right):
    return None if left is None or right is None else left - right


def status(values):
    if any(value is None for value in values):
        return '待核验'
    return '一致' if all(balanced(value) for value in values) else '差异'


def canon(value):
    dimensions = {}
    for part in (value or '').split(','):
        if not part.strip():
            continue
        kind, separator, code = part.strip().partition('_&_')
        if not separator or not kind or not code or kind in dimensions:
            raise ValueError(f'核算维度无法唯一解析 {value}')
        dimensions[kind] = code
    return ','.join(f'{kind}_&_{dimensions[kind]}' for kind in sorted(dimensions))


def financial_row(rows, vouchers, closed, balance_extract_available, voucher_extract_available, ordinary_key):
    if len(rows) == 1:
        row = rows[0]
    else:
        row = {}
    opening = difference(numeric(row.get('start_debit')), numeric(row.get('start_credit')))
    absent_ordinary_key = not rows and not vouchers and balance_extract_available and ordinary_key
    if absent_ordinary_key or (not rows and vouchers and balance_extract_available and not closed):
        opening = ZERO

    debit = sum((amount(v['debit']) for v in vouchers), ZERO)
    credit = sum((amount(v['credit']) for v in vouchers), ZERO)
    posted_debit = sum((amount(v['debit']) for v in vouchers if v['voucher_status'] == 3), ZERO)
    posted_credit = sum((amount(v['credit']) for v in vouchers if v['voucher_status'] == 3), ZERO)
    posted_ending = None if opening is None or not voucher_extract_available else opening + posted_debit - posted_credit
    if closed:
        ending = difference(numeric(row.get('end_debit')), numeric(row.get('end_credit')))
        finance_debit, finance_credit = numeric(row.get('current_debit')), numeric(row.get('current_credit'))
        if absent_ordinary_key:
            ending = finance_debit = finance_credit = ZERO
    else:
        ending = None if opening is None or not voucher_extract_available else opening + debit - credit
        finance_debit, finance_credit = (debit, credit) if voucher_extract_available else (None, None)
    return dict(opening=opening, finance=ending, finance_debit=finance_debit, finance_credit=finance_credit,
                posted_finance=posted_ending, voucher_debit=debit, voucher_credit=credit,
                posted_debit=posted_debit, posted_credit=posted_credit,
                source_count=len(rows), voucher_count=len(vouchers))


def numeric(value):
    return None if value is None or value == '' else amount(value)


def card_result(card, details, rule, configs, fiscal, cutoff, close_time):
    # 维度来源为卡片时，配置里的固定维度只是占位（常见 2_&_），不参与解析。
    mappings = {(row['wait_share_subject_code'], row['wait_share_accounting_dimension_source'],
                 canon(row['wait_share_accounting_dimension'])
                 if row['wait_share_accounting_dimension_source'] == 0 else '') for row in configs}
    if rule is None or len(mappings) != 1:
        raise ValueError('策略或待摊科目与维度映射缺失或不唯一')
    subject, dimension_source, fixed_dimension = next(iter(mappings))
    if not subject or dimension_source not in (0, 1):
        raise ValueError('待摊科目或维度来源缺失')
    dim = canon(card['accounting_dimension']) if dimension_source == 1 else fixed_dimension
    if len({row['fiscal_period'] for row in details}) != len(details):
        raise ValueError('卡片同期间有多条摊销明细')
    successful = sum((amount(row['amortize_amount']) for row in details if row['amortize_status'] == 1), ZERO)
    through_period = sum((amount(row['amortize_amount']) for row in details
                          if row['amortize_status'] == 1 and row['fiscal_period'] <= fiscal), ZERO)
    gross = amount(card['wait_amortize_amount'])
    plan = sum((amount(row['amortize_amount']) for row in details), ZERO)
    first_period = min((row['fiscal_period'] for row in details), default=None)
    remaining = gross - through_period
    created = str(card['create_time'])
    eligible = created < cutoff or (first_period is not None and first_period <= fiscal
                                    and (not close_time or created <= close_time))
    if card['card_status'] == 3:
        category = '异常完成排除'
    elif not eligible:
        category = '期后业务排除'
    elif remaining == 0 and (through_period or card['card_status'] == 1):
        category = '已关闭排除'
    else:
        category = '纳入'
    return dict(card, subject_code=subject, dimension=dim, first_period=first_period,
                included=category == '纳入', category=category, gross=gross, successful=through_period,
                future_success=successful-through_period, remaining=remaining, rule_name=rule['share_rule_name'],
                rule_status=rule['share_rule_status'], strategy_rows=len(configs),
                plan_difference=plan-gross, master_success_difference=successful-amount(card['amortize_amount']),
                master_remaining_difference=gross-successful-amount(card['no_amortize_amount']))


def matched_voucher(details, card, by_voucher):
    ids = {part.strip() for part in str(details.get('voucher_id') or '').split(',') if part.strip()}
    lines = [row for ref in ids for row in by_voucher[(ref, card['subject_code'])]]
    expected = amount(details['amortize_amount'])
    credits = [amount(row['credit']) - amount(row['debit']) for row in lines]
    actual = sum(credits, ZERO) if credits else None
    if len([value for value in credits if balanced(value - expected)]) == 1:
        actual = next(value for value in credits if balanced(value - expected))
    return dict(card=card['amortize_card_code'], expected=expected, voucher_amount=actual,
                difference=difference(expected, actual), status=status([difference(expected, actual)]),
                voucher_ids=sorted(ids), voucher_detail_ids=[row['voucher_detail_id'] for row in lines],
                voucher_dimensions=sorted({canon(row['accounting_dimension']) for row in lines}))


def special_results(special_cards, groups, finance, closed):
    rows = []
    claimed = Counter(account for _, gross, acc in special_cards for account in (gross, acc))
    for (mode, gross_key, acc_key), cards in sorted(special_cards.items()):
        gross_balance = finance.get(gross_key, {}).get('finance')
        acc_balance = finance.get(acc_key, {}).get('finance')
        claim_conflict = any(groups.get(key) or claimed[key] > 1 for key in (gross_key, acc_key))
        prior_basis = mode == 'prior_basis'
        if claim_conflict or (prior_basis and not closed):
            gross_balance = acc_balance = None
        acc_credit = None if acc_balance is None else -acc_balance
        gross = sum((card['gross'] for card in cards), ZERO)
        successful = sum((card['successful'] for card in cards), ZERO)
        remaining = sum((card['remaining'] for card in cards), ZERO)
        if mode == 'patent':
            gross_diff = difference(gross, gross_balance)
            acc_diff = difference(successful, acc_credit)
            compared = dict(gross_card=gross, amortized_card=successful, gross_difference=gross_diff,
                            amortized_difference=acc_diff, status=status([gross_diff, acc_diff]))
        else:
            net = difference(gross_balance, acc_credit)
            business = gross if prior_basis else remaining
            delta = difference(business, net)
            compared = dict(card_balance=business, finance_net=net, difference=delta, status=status([delta]))
        rows.append(dict(mode=mode, cards=[card['amortize_card_code'] for card in cards],
                         gross_key=gross_key, accumulated_key=acc_key, conflict=claim_conflict,
                         gross_finance=gross_balance, amortized_finance=acc_credit, **compared))
    return rows, set(claimed)


def analyze(source, prior=None):
    data, scope = source['results'], source['scope']
    special = source.get('special', {})
    month_start, next_month_start = month_bounds(scope['month'])
    cutoff, fiscal = next_month_start.isoformat(), scope['fiscal_period']
    period = checked_period([source['period']], month_start, next_month_start, fiscal)
    closed = int(period['close_account_status']) == 1
    close_time = str(period['close_time']) if closed and period.get('close_time') else None
    names = {row['subject_code']: row['subject_full_name'] for row in data['subjects']}
    leaf_subjects = {row['subject_code'] for row in data['subjects'] if row['is_last_level'] == 1}
    departments = {str(row['id']): row['department'] for row in data['departments']}
    auxiliary = {row['auxiliary_material_code']: row['auxiliary_material_name'] for row in data['auxiliary']}

    def label(dimension):
        return '；'.join((departments if kind == '2' else auxiliary).get(code, code)
                        for kind, code in (part.split('_&_', 1) for part in dimension.split(',') if part)) or '无维度'

    configs, details, rules = defaultdict(list), defaultdict(list), {}
    for row in data['configs']:
        configs[row['share_rule_id']].append(row)
    for row in data['details']:
        details[row['amortize_card_code']].append(row)
    for row in data['rules']:
        rules[row['share_rule_id']] = row

    issues, cards, groups, special_cards = [], [], defaultdict(list), defaultdict(list)
    ordinary_subjects = set(scope.get('extra_subjects', []))
    checks, by_voucher = [], defaultdict(list)
    balance_rows, flow_rows = defaultdict(list), defaultdict(list)
    for field, index in (('balances', balance_rows), ('vouchers', flow_rows)):
        for row in data[field]:
            try:
                dim = canon(row['accounting_dimension'])
            except ValueError as error:
                issues.append(dict(source=field, issue=str(error)))
                continue
            index[(row['subject_code'], dim)].append(row)
            if field == 'vouchers':
                by_voucher[(str(row['voucher_id']), row['subject_code'])].append(row)

    if not data['balances']:
        issues.append(dict(source='balances', issue='目标期财务余额为空'))
    if not (closed or data['vouchers']):
        issues.append(dict(source='vouchers', issue='未结账且目标期没有相关凭证，期末和发生额缺数'))

    code_counts = Counter(row['amortize_card_code'] for row in data['cards'])
    for code in sorted(set(special) - set(code_counts)):
        issues.append(dict(card=code, issue='配置的特殊卡片在当前范围无主档'))
    for card in data['cards']:
        code, rule_id = card['amortize_card_code'], card['share_rule_id']
        try:
            if code_counts[code] != 1:
                raise ValueError('卡片号不唯一')
            result = card_result(card, details[code], rules.get(rule_id), configs[rule_id], fiscal, cutoff, close_time)
            subject = result['subject_code']
            if subject not in leaf_subjects:
                raise ValueError(f'待摊科目 {subject} 缺失或非末级')
        except (ValueError, ArithmeticError) as error:
            issues.append(dict(card=code, issue=str(error)))
            for config in configs[rule_id]:
                if config['wait_share_subject_code']:
                    ordinary_subjects.add(config['wait_share_subject_code'])
            continue
        cards.append(result)
        for field in ('plan_difference', 'master_success_difference', 'master_remaining_difference'):
            if not balanced(result[field]):
                issues.append(dict(card=code, issue=field, difference=result[field]))
        dim = result['dimension']
        if code in special:
            spec = special[code]
            gross_key, acc_key = (spec['original_subject'], dim), (spec['accumulated_subject'], dim)
            if not {gross_key[0], acc_key[0]} <= leaf_subjects:
                issues.append(dict(card=code, issue='特殊卡片的原值或累计摊销科目缺失或非末级'))
            elif result['included']:
                special_cards[(spec['mode'], gross_key, acc_key)].append(result)
            elif (spec['mode'] == 'net_balance' and spec.get('check_prior_basis')
                  and result['category'] == '期后业务排除' and closed and close_time
                  and str(card['create_time']) > close_time and result['first_period'] and result['first_period'] > fiscal):
                special_cards[('prior_basis', gross_key, acc_key)].append(result)
        else:
            ordinary_subjects.add(subject)
            if result['included']:
                groups[(subject, dim)].append(result)
        for row in details[code]:
            if row['fiscal_period'] == fiscal and row['amortize_status'] == 1:
                try:
                    checks.append(matched_voucher(row, result, by_voucher))
                except (ValueError, ArithmeticError) as error:
                    issues.append(dict(card=code, issue=f'关联凭证金额或核算维度异常 {error}'))

    finance = {}
    for key in sorted(set(balance_rows) | set(flow_rows) | set(groups)):
        try:
            finance[key] = financial_row(balance_rows[key], flow_rows[key], closed,
                                         bool(data['balances']), bool(data['vouchers']), key in groups)
        except (ValueError, ArithmeticError) as error:
            issues.append(dict(key=key, issue=f'财务来源金额异常 {error}'))
            finance[key] = {'finance': None, 'posted_finance': None}
        if len(balance_rows[key]) > 1:
            issues.append(dict(key=key, issue='同完整维度有多条财务余额'))

    special_output, claimed = special_results(special_cards, groups, finance, closed)
    # Expose prior-period differences only as review evidence.
    if prior and any(prior['scope'].get(k) != scope[k] for k in ('account_set', 'org_code', 'account_book_code', 'currency')):
        raise ValueError('上期分析的账套、组织、账簿或币种与本期不一致')
    prior_groups = {tuple(row['key']): row for row in prior['ordinary']} if prior else {}
    ordinary = []
    for key in sorted(set(groups) | set(finance)):
        subject, dim = key
        if subject not in ordinary_subjects or (key in claimed and key not in groups):
            continue
        card_rows = groups[key]
        business = sum((row['remaining'] for row in card_rows), ZERO)
        row = finance[key]
        financial = row['finance'] if key not in claimed else None
        if financial == 0 and not card_rows and row['finance_debit'] == row['finance_credit'] == 0:
            continue
        delta = difference(business, financial)
        ordinary.append(dict(key=key, subject_name=names.get(subject, subject), dimension_name=label(dim),
                             cards=[card['amortize_card_code'] for card in card_rows], business=business,
                             **dict(row, finance=financial), difference=delta, status=status([delta]),
                             prior_difference=prior_groups.get(key, {}).get('difference'),
                             posted_difference=difference(business, row['posted_finance'])))

    special_subjects = {value for spec in special.values() for value in (spec['original_subject'], spec['accumulated_subject'])}
    unmatched_special = [dict(key=key, **row) for key, row in finance.items() if key[0] in special_subjects
                         and key not in claimed and key[0] not in ordinary_subjects and row['finance'] != 0]
    return dict(scope=scope, period=period, queried_at=source['queried_at'],
                finance_basis='已结账正式期末及发生额' if closed else '未结账暂核：期初＋全状态凭证推算',
                ordinary=ordinary, special=special_output, unmatched_special_finance=unmatched_special, cards=cards,
                voucher_checks=checks, voucher_status_counts=Counter(row['voucher_status'] for row in data['vouchers']),
                issues=issues, finance_rows=[dict(key=key, **row) for key, row in finance.items()],
                vouchers=data['vouchers'], special_configuration=special)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--previous-analysis', type=Path, help='可选同范围的上期分析，仅供差额对照')
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--stamp', help='可选 YYYYMMDD，覆盖交付文件日期戳')
    args = parser.parse_args(argv)
    source = json.loads(args.source.read_text(encoding='utf-8'))
    prior = json.loads(args.previous_analysis.read_text(encoding='utf-8')) if args.previous_analysis else None
    results = analyze(source, prior)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2, default=str) + '\n', encoding='utf-8')
    from check_summaries import asset_report
    asset_report(results, args.output)
    from amortization_output import render
    render(args.output, args.source, out_dir=args.output.parent, stamp=args.stamp)
    summaries = results['ordinary'] + results['special']
    print(json.dumps(dict(finance_basis=results['finance_basis'], statuses=Counter(row['status'] for row in summaries),
                          voucher_checks=len(results['voucher_checks']), issues=len(results['issues'])), ensure_ascii=False))


if __name__ == '__main__':
    main()

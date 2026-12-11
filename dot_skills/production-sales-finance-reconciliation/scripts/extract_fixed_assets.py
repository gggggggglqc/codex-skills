"""Extract one fixed-asset reconciliation scope using read-only queries."""

import argparse
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path

from reconciliation_db import connect

SQL_FILE = Path(__file__).resolve().parent.parent / 'sql' / 'fixed-assets.sql'
QUERIES = ('configs', 'current_flows', 'balances', 'masters', 'history', 'vouchers', 'period', 'merge_links')


def month_bounds(month):
    start = date.fromisoformat(month + '-01')
    end = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    return start, end


def checked_period(rows, month_start, next_month_start, fiscal_period):
    if len(rows) != 1:
        raise ValueError(f'目标自然月应有一个账期记录，实际 {len(rows)} 条')
    row = rows[0]
    if str(row['business_date_start'])[:10] != str(month_start) or str(row['business_date_end'])[:10] != str(next_month_start - timedelta(days=1)):
        raise ValueError('账期日期与目标自然月不符')
    if fiscal_period is not None and row['fiscal_period'] != fiscal_period:
        raise ValueError(f"实际会计期间为 {row['fiscal_period']}，与输入 {fiscal_period} 不符")
    if row['close_account_status'] not in (0, 1, '0', '1'):
        raise ValueError('未知结账状态')
    return row


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--month', required=True, help='自然月 YYYY-MM')
    parser.add_argument('--account-set', required=True, type=int)
    parser.add_argument('--org', required=True)
    parser.add_argument('--book', required=True)
    parser.add_argument('--currency', default='CNY')
    parser.add_argument('--fiscal-period', help='预期会计期间，实际期间取自账期表')
    parser.add_argument('--next-fiscal-period', help='相邻会计期间，用于核正式期末与下期初的衔接')
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--read-timeout', default=120, type=int)
    args = parser.parse_args(argv)
    start, end = month_bounds(args.month)
    params = dict(account_set=args.account_set, org_code=args.org, account_book_code=args.book,
                  currency=args.currency, month_start=start, next_month_start=end,
                  fiscal_period=args.fiscal_period, next_fiscal_period=args.next_fiscal_period)
    statements = [sql.strip() for sql in SQL_FILE.read_text(encoding='utf-8').split(';') if sql.strip()]
    if len(statements) != len(QUERIES):
        raise ValueError('固资取数 SQL 与取数清单数量不符')
    queries = dict(zip(QUERIES, statements))
    with connect(read_timeout=args.read_timeout, database='fms_bill') as connection:
        with connection.cursor() as cursor:
            cursor.execute(queries['period'], params)
            periods = cursor.fetchall()
            params['fiscal_period'] = checked_period(periods, start, end, args.fiscal_period)['fiscal_period']
            results = []
            voucher_batches = []
            for name, statement in queries.items():
                if name == 'period':
                    rows = periods
                elif name == 'merge_links':
                    rows = []
                    for first in range(0, len(voucher_batches), 300):
                        chunk = voucher_batches[first:first+300]
                        slots = ','.join(['%s'] * len(chunk))
                        cursor.execute(statement.format(batch_numbers=slots), chunk)
                        rows.extend(cursor.fetchall())
                else:
                    cursor.execute(statement, params)
                    rows = cursor.fetchall()
                    if name == 'vouchers':
                        voucher_batches = sorted({row['resource_no'] for row in rows if row['voucher_resource'] == 22 and row['resource_no']})
                results.append(dict(name=name, rows=rows))
                print(f'{name} {len(rows)}', flush=True)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(queried_at=datetime.now(timezone(timedelta(hours=8))).isoformat(),
                   scope=dict(params, month=args.month), results=results)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()

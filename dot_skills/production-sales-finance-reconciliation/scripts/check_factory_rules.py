#!/usr/bin/env python3
"""执行工厂财务规则 1–7，输出分组核对、两侧证据和汇总。"""

import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from reconciliation_db import connect


ROOT = Path(__file__).resolve().parents[1]
DIMENSIONS = ('factory_code', 'warehouse_code', 'material_code')
REPORT_KEYS = ('factory_code', 'link_id', 'material_code', 'base_unit_code')
MATERIAL_KEYS = ('factory_code', 'warehouse_code', 'order_id', 'link_id', 'material_code', 'base_unit_code')
AMOUNT_RULES = {4, 5, 6}
BUSINESS_FINISH_QTY = '(COALESCE(d.actual_num, 0) + COALESCE(d.defective_actual_num, 0))'
DETAIL_FIELDS = (
    'source', 'row_id', 'order_id', 'link_id', 'source_detail_id', 'business_time',
    'factory_code', 'warehouse_code', 'material_code', 'base_unit_code',
    'product_type', 'calc_status', 'valid_status', 'metric', 'issue',
)


@dataclass(frozen=True)
class Query:
    source: str
    sql: str
    params: tuple


def codes_scope(args, factory, warehouse, material):
    clauses, values = [], []
    for column, codes in ((factory, args.factory), (warehouse, args.warehouse), (material, args.material)):
        if column and codes:
            clauses.append(f" AND {column} IN ({', '.join(['%s'] * len(codes))})")
            values.extend(codes)
    return ''.join(clauses), tuple(values)


def business_finish(args, start, end, *, metric, main_only=False):
    expr = f"{BUSINESS_FINISH_QTY} * d.cost_price" if metric == 'amount' else BUSINESS_FINISH_QTY
    scope, values = codes_scope(args, 'h.factory_code', 'h.warehouse_code', 'd.material_code')
    main = ' AND d.product_type = 1' if main_only else ''
    return Query('iom_finish', f"""
SELECT d.detail_id AS row_id, h.stock_order_id AS order_id,
       d.report_work_order_detail_id AS link_id, h.billing_time AS business_time,
       h.factory_code, h.warehouse_code, d.material_code, d.base_unit_code,
       d.product_type, {expr} AS metric
FROM erp_iom.finish_job_stock_order_detail d
JOIN erp_iom.finish_job_stock_order h ON h.stock_order_id = d.stock_order_id
WHERE h.billing_time >= %s AND h.billing_time < %s{main}{scope}""".strip(), (start, end, *values))


def finance_finish(args, start, end):
    scope, values = codes_scope(args, 'f.factory_code', 'f.warehouse_code', 'f.material_code')
    return Query('finance_finish', f"""
SELECT f.finance_finish_job_id AS row_id, f.stock_order_id AS order_id,
       f.report_work_order_detail_id AS link_id, f.stock_order_detail_id AS source_detail_id,
       f.billing_time AS business_time, f.factory_code, f.warehouse_code, f.material_code,
       f.base_unit_code, f.product_type, f.arrive_num AS metric
FROM erp_iom.finance_finish_job f
WHERE f.billing_time >= %s AND f.billing_time < %s{scope}""".strip(), (start, end, *values))


def completion_quantity(args):
    if args.completion_source == 'business' or (
        args.completion_source == 'auto' and args.end <= args.finance_start
    ):
        return [business_finish(args, args.start, args.end, metric='quantity')]
    if args.completion_source == 'finance' or args.start >= args.finance_start:
        return [finance_finish(args, args.start, args.end)]
    return [
        business_finish(args, args.start, args.finance_start, metric='quantity'),
        finance_finish(args, args.finance_start, args.end),
    ]


def build_queries(rule, args):
    if rule == 1:
        scope, values = codes_scope(args, 'h.factory_code', None, 'd.material_code')
        warehouses, warehouse_values = codes_scope(args, None, 'i.warehouse_code', None)
        if warehouses:
            scope += f"""
  AND EXISTS (
      SELECT 1 FROM erp_iom.finish_job_stock_order_detail f
      JOIN erp_iom.finish_job_stock_order i ON i.stock_order_id = f.stock_order_id
      WHERE f.report_work_order_detail_id = d.detail_id AND f.product_type = 1{warehouses}
  )"""
        reports = Query('mes_report', f"""
SELECT d.detail_id AS row_id, d.detail_id AS link_id, h.report_work_order_id AS order_id,
       h.create_time AS business_time, h.factory_code, d.material_code, d.base_unit_code,
       0 AS metric
FROM mes_aps.report_work_order_detail d
JOIN mes_aps.report_work_order h ON h.report_work_order_id = d.report_work_order_id
WHERE h.create_time >= %s AND h.create_time < %s{scope}""".strip(),
                        (args.start, args.end, *values, *warehouse_values))
        return [business_finish(args, args.start, args.end, metric='quantity', main_only=True)], [reports]

    if rule in (2, 3, 4, 5):
        left = completion_quantity(args) if rule in (2, 3) else [
            business_finish(args, args.start, args.end, metric='amount')
        ]
        return left, [cost_query(args, rule)]

    if rule == 6:
        scope, values = codes_scope(args, 'h.factory_code', 'h.warehouse_code', 'd.material_code')
        outsourced = Query('finance_outsourcing', f"""
SELECT d.id AS row_id, h.outsourcing_order_id AS order_id,
       h.stock_order_id AS link_id, d.detail_id AS source_detail_id,
       h.order_billing_time AS business_time, h.factory_code, h.warehouse_code, d.material_code,
       d.product_type, h.calc_status, (h.calc_status = 2) AS valid_status,
       d.outsourcing_not_tax_freight_cost AS metric
FROM erp_cost.outsourcing_order_detail d
JOIN erp_cost.outsourcing_order h ON h.outsourcing_order_id = d.outsourcing_order_id
WHERE h.order_billing_time >= %s AND h.order_billing_time < %s
  AND h.outsourcing_order_type = 2{scope}""".strip(), (args.start, args.end, *values))
        return [cost_query(args, rule)], [outsourced]

    iom_scope, iom_values = codes_scope(args, 'h.factory_code', 'h.warehouse_code', 'd.material_code')
    mes_scope, mes_values = codes_scope(args, 'h.factory_code', 'h.emit_warehouse_code', 'd.material_code')
    iom = Query('iom_take', f"""
SELECT d.detail_id AS row_id, d.stock_order_id AS source_detail_id,
       h.material_order_id AS order_id, d.material_order_detail_id AS link_id,
       h.billing_time AS business_time, h.factory_code, h.warehouse_code,
       d.material_code, d.base_unit_code, d.actual_num AS metric
FROM erp_iom.take_material_stock_order_detail d
JOIN erp_iom.take_material_stock_order h ON h.stock_order_id = d.stock_order_id
WHERE h.billing_time >= %s AND h.billing_time < %s AND h.order_type = 5{iom_scope}""".strip(),
                (args.start, args.end, *iom_values))
    mes = Query('mes_take', f"""
SELECT d.detail_id AS row_id, d.detail_id AS link_id, d.take_material_order_id AS order_id,
       h.take_time AS business_time, h.factory_code, h.emit_warehouse_code AS warehouse_code,
       d.material_code, d.base_unit_code, d.base_unit_apply_num AS metric
FROM mes_aps.take_material_order_detail d
JOIN mes_aps.take_material_order h ON h.take_material_order_id = d.take_material_order_id
WHERE h.take_time >= %s AND h.take_time < %s AND h.take_order_type = 2{mes_scope}""".strip(),
                (args.start, args.end, *mes_values))
    return [iom], [mes]


def cost_query(args, rule):
    scope, values = codes_scope(args, 'c.factory_code', 'c.warehouse_code', 'c.material_code')
    if rule in (3, 5):
        metric = {3: 'produce_num', 5: 'actual_produce_amount'}[rule]
        return Query('produce_cost', f"""
SELECT c.cost_price_id AS row_id, c.factory_code, c.warehouse_code,
       c.material_code, c.{metric} AS metric
FROM erp_cost.produce_cost c
WHERE c.calc_month = %s{scope}""".strip(), (args.month_start, *values))
    metric = {2: 'finish_num', 4: 'total_cost', 6: 'outside_cost'}[rule]
    return Query('cost_root', f"""
SELECT c.cost_detail_id AS row_id, c.source_id AS source_detail_id, c.factory_code,
       c.warehouse_code, c.material_code, c.product_type, c.status AS calc_status,
       (c.status = 20) AS valid_status, c.{metric} AS metric
FROM erp_cost.produce_cost_detail c
WHERE c.calc_month = %s AND c.parent_id = 'root'{scope}""".strip(), (args.month_start, *values))


def fetch(connection, queries):
    rows = []
    with connection.cursor() as cursor:
        for query in queries:
            cursor.execute(query.sql, query.params)
            rows.extend(dict(row, source=query.source) for row in cursor.fetchall())
    return rows


def group_rows(rows, keys):
    identities = Counter((row['source'], row.get('row_id')) for row in rows)
    groups = defaultdict(list)
    for row in rows:
        row_id = row.get('row_id')
        issues = []
        if row_id in (None, ''):
            issues.append('MISSING_ID')
        elif identities[(row['source'], row_id)] > 1:
            issues.append('DUPLICATE_ID')
        if 'valid_status' in row and not row['valid_status']:
            issues.append('UNREADY_CALCULATION')
        if row.get('metric') is None:
            issues.append('MISSING_VALUE')
        if any(row.get(key) in (None, '') for key in keys):
            issues.append('MISSING_DIMENSION')
        row['issue'] = ','.join(issues)
        group = tuple(row.get(key) for key in keys)
        groups[group].append(row)
    return groups


def total(rows, suppress=False):
    if suppress or not rows or any(row['issue'] for row in rows):
        return None
    return sum((Decimal(str(row['metric'])) for row in rows if not row['issue']), Decimal(0))


def compare(rule, left_rows, right_rows):
    keys = {1: REPORT_KEYS, 7: MATERIAL_KEYS}.get(rule, DIMENSIONS)
    left_groups = group_rows(left_rows, keys)
    right_groups = group_rows(right_rows, keys)
    result = []
    for key in sorted(left_groups.keys() | right_groups.keys(), key=str):
        left = left_groups.get(key, [])
        right = right_groups.get(key, [])
        issues = {issue for row in left + right for issue in row['issue'].split(',') if issue}
        units = {row.get('base_unit_code') for row in left} if rule in (2, 3) else set()
        bad_unit = bool(units and (len(units) > 1 or units & {None, ''}))
        if bad_unit:
            issues.add('BASE_UNIT_REVIEW')
        left_value, right_value = total(left, bad_unit), total(right, bad_unit)
        if rule == 1 and right and not issues:
            # Apply the selected linked inbound quantities to the matched report detail.
            right_value = left_value if left else Decimal(0)
        if (rule == 6 and not issues and not right and left_value == 0):
            # Non-outsourced roots normally carry a zero outsourcing amount.
            continue
        diff = left_value - right_value if left_value is not None and right_value is not None and not issues else None
        status = ('REVIEW' if issues else 'LEFT_ONLY' if not right else 'RIGHT_ONLY' if not left
                  else 'MATCH' if diff == 0 else 'DIFF')
        item = dict(zip(keys, key))
        if rule in (2, 3):
            item['base_unit_code'] = ','.join(sorted(str(unit) for unit in units if unit))
        item.update(left_rows=len(left), right_rows=len(right), left_value=left_value,
                    right_value=right_value, diff=diff, status=status, issues=','.join(sorted(issues)))
        if rule in AMOUNT_RULES and diff is not None:
            item['diff_2dp'] = diff.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        result.append(item)
    return result


def write_csv(path, records, fields):
    def safe_cell(value):
        if isinstance(value, str) and value.startswith(('=', '+', '-', '@', '\t', '\r')):
            return "'" + value
        return value
    with path.open('w', encoding='utf-8-sig', newline='') as output:
        writer = csv.writer(output)
        writer.writerow(fields)
        writer.writerows([safe_cell(record.get(field)) for field in fields] for record in records)


def export_sql(path, plan):
    from pymysql.converters import escape_item

    blocks = ["SET SESSION time_zone = '+08:00';", 'START TRANSACTION READ ONLY;']
    for rule, sides in plan.items():
        for side, queries in zip(('left', 'right'), sides):
            for query in queries:
                params = tuple(escape_item(value, 'utf8mb4') for value in query.params)
                blocks.append(f"-- Rule {rule}, {side}, {query.source}\n{query.sql % params};")
    blocks.append('ROLLBACK;')
    path.write_text('\n\n'.join(blocks) + '\n', encoding='utf-8')


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--month', required=True, help='核算年月 YYYY-MM')
    parser.add_argument('--rule', type=int, choices=range(1, 8), action='append', help='可重复，默认全选')
    parser.add_argument('--output', type=Path, required=True, help='新输出目录')
    parser.add_argument('--sql-only', action='store_true', help='只生成 SQL')
    parser.add_argument('--completion-source', choices=('auto', 'business', 'finance'), default='auto',
                        help='规则 2、3 完工数量来源，auto 按生效日切分')
    parser.add_argument('--finance-start', type=date.fromisoformat, default=date(2026, 12, 1),
                        help='财务完工生效日，默认 2026-12-01')
    parser.add_argument('--start-date', type=date.fromisoformat, help='指定首日，规则 1、7 可限定月内日期')
    parser.add_argument('--end-date', type=date.fromisoformat, help='指定末日（含），规则 1、7 可限定月内日期')
    parser.add_argument('--stamp', help='输出文件名日期戳 YYYYMMDD，默认取数据查询日期')
    for flag, label in (('factory', '工厂'), ('warehouse', '仓库'), ('material', '物料')):
        parser.add_argument(f'--{flag}', action='append', help=f'{label}编码，可重复')
    args = parser.parse_args()
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', args.month):
        parser.error('--month 应为 YYYY-MM')
    try:
        args.month_start = date.fromisoformat(args.month + '-01')
        month_end = (args.month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
        args.start = args.start_date or args.month_start
        args.end = args.end_date + timedelta(days=1) if args.end_date else month_end
    except (ValueError, OverflowError):
        parser.error('日期范围无效')
    args.rule = sorted(set(args.rule or range(1, 8)))
    if not args.month_start <= args.start < args.end <= month_end:
        parser.error('业务起止日必须位于所选账期')
    if args.stamp and not re.fullmatch(r'\d{8}', args.stamp):
        parser.error('--stamp 应为 YYYYMMDD')
    if (args.start != args.month_start or args.end != month_end) and set(args.rule) - {1, 7}:
        parser.error('按月成本规则 2–6 要求完整业务月')
    for codes in (args.factory, args.warehouse, args.material):
        if codes and any(not re.fullmatch(r'[A-Za-z0-9_.-]+', code) for code in codes):
            parser.error('编码仅允许字母、数字、点、下划线和连字符')
    return args


def main():
    args = parse_args()
    plan = {rule: build_queries(rule, args) for rule in args.rule}
    args.output.mkdir(parents=True, exist_ok=False)
    export_sql(args.output / 'erp-mysql.sql', plan)
    if args.sql_only:
        print(args.output)
        return 0

    version = (ROOT / 'VERSION').read_text(encoding='utf-8').splitlines()[0]
    summary = {'version': version, 'month': args.month, 'start': args.start, 'end_exclusive': args.end,
               'factory_codes': args.factory, 'warehouse_codes': args.warehouse, 'material_codes': args.material,
               'rules': []}
    failed = False
    try:
        with closing(connect(read_timeout=600)) as connection:
            for rule, (left_queries, right_queries) in plan.items():
                try:
                    left_rows, right_rows = fetch(connection, left_queries), fetch(connection, right_queries)
                    rows = compare(rule, left_rows, right_rows)
                    for name, records in (('left', left_rows), ('right', right_rows)):
                        write_csv(args.output / f'rule{rule}_{name}.csv', records, DETAIL_FIELDS)
                    fields = ('factory_code', 'warehouse_code', 'order_id', 'link_id', 'material_code',
                              'base_unit_code', 'left_rows', 'right_rows', 'left_value', 'right_value',
                              'diff', 'diff_2dp', 'status', 'issues')
                    write_csv(args.output / f'rule{rule}.csv', rows, fields)
                    counts = dict(Counter(row['status'] for row in rows))
                    state = ('NO_DATA' if not rows else
                             'NEEDS_REVIEW' if set(counts) - {'MATCH'} else 'OK')
                    summary['rules'].append({
                        'rule': rule, 'state': state, 'left_rows': len(left_rows), 'right_rows': len(right_rows),
                        'counts': counts, 'left_sources': [q.source for q in left_queries],
                        'right_sources': [q.source for q in right_queries],
                    })
                except Exception as error:
                    summary['rules'].append({'rule': rule, 'state': 'ERROR', 'error_type': type(error).__name__,
                                             'error_code': next((x for x in error.args if isinstance(x, int)), None)})
                    failed = True
    except Exception as error:
        summary['connection_error'] = type(error).__name__
        failed = True
    (args.output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str) + '\n',
                                             encoding='utf-8')
    from check_summaries import factory_report
    factory_report(summary, args.output)
    from factory_rules_output import render
    render(args.output / 'summary.json', out_dir=args.output, stamp=args.stamp)
    print(f"{args.output}\n技能版本：{version}")
    return int(failed)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (FileExistsError, ImportError) as error:
        print(type(error).__name__, file=sys.stderr)
        raise SystemExit(1)

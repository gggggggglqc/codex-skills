"""Read-only FMS production log vs finance documents comparison."""
import argparse
import csv
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal as D
from pathlib import Path

from reconciliation_db import connect


def dump(name, value):
    (OUT / (name + '.json')).write_text(json.dumps(value, ensure_ascii=False, default=str, indent=2), encoding='utf-8')


def fetch():
    queries = {
        'fms': """SELECT r.business_code,r.warehouse_code,d.material_code,
          CASE WHEN r.psi_group_type IN (801,804) THEN 'in' ELSE 'out' END direction,
          SUM(d.num) qty,SUM(d.production_tax_cost) amount,
          MIN(r.create_time) first_sync,MAX(r.update_time) last_sync,COUNT(*) n
          FROM fms_cost.psi_factory_product_business_record r
          JOIN fms_cost.psi_factory_product_business_record_detail d ON d.record_id=r.record_id
          WHERE r.business_date >= %s AND r.business_date < %s AND r.psi_group_type IN (801,802,803,804)
          GROUP BY r.business_code,r.warehouse_code,d.material_code,direction""",
        'finance_in': """SELECT finance_finish_job_id,
          COALESCE(NULLIF(stock_order_id,''), main_stock_order_id) business_code,
          stock_order_detail_id,main_stock_order_id,warehouse_code,material_code,
          master_material_code,product_type,arrive_num qty,cost_price,
          report_work_order_detail_id,cost_source_id,update_time
          FROM erp_iom.finance_finish_job WHERE billing_time >= %s AND billing_time < %s""",
        'finance_out': """SELECT h.finance_take_material_id business_code,
          h.take_material_stock_order_id,h.take_material_order_id,h.finish_job_stock_order_id,
          h.emit_warehouse_code warehouse_code,h.material_code parent_material,d.detail_id,
          d.material_code,d.base_unit_apply_num base_qty,
          d.cost_price,d.company_cost_price,d.cost_source,h.update_time
          FROM erp_iom.finance_take_material h JOIN erp_iom.finance_take_material_detail d
          ON d.finance_take_material_id=h.finance_take_material_id
          WHERE h.billing_time >= %s AND h.billing_time < %s""",
    }
    with connect() as conn, conn.cursor() as cursor:
        for name, sql in queries.items():
            cursor.execute(sql, (START, END))
            rows = cursor.fetchall()
            dump(name, rows)
            print(name, len(rows), flush=True)


def analyze():
    data = {name: json.loads((OUT / (name + '.json')).read_text(encoding='utf-8'))
            for name in ['fms', 'finance_in', 'finance_out']}
    a = defaultdict(lambda: {'fms_qty': D(0), 'fms_amount': D(0), 'finance_qty': D(0),
                             'finance_amount': D(0), 'finance_base_qty': D(0),
                             'finance_rows': 0, 'fms_rows': 0})
    for x in data['fms']:
        v = a[(x['direction'], x['business_code'], x['warehouse_code'], x['material_code'])]
        v['fms_qty'] += D(x['qty']); v['fms_amount'] += D(x['amount']); v['fms_rows'] += 1
    for name, direction in [('finance_in', 'in'), ('finance_out', 'out')]:
        for x in data[name]:
            v = a[(direction, x['business_code'], x['warehouse_code'], x['material_code'])]
            qty = D(x['base_qty'] or 0) if direction == 'out' else D(x['qty'])
            price = D(x['cost_price'] or '0')
            v['finance_qty'] += qty; v['finance_amount'] += qty * price; v['finance_rows'] += 1
            v['finance_base_qty'] += D(x.get('base_qty') or 0)
    summary = defaultdict(lambda: {'count': 0, 'fms_qty': D(0), 'finance_qty': D(0),
                                   'fms_amount': D(0), 'finance_amount': D(0), 'signed_net': D(0)})
    rows = []
    for key, v in a.items():
        direction, doc, wh, material = key
        if not v['fms_rows']:
            category = 'finance_only'
        elif not v['finance_rows']:
            category = 'fms_only'
        elif v['fms_qty'] != v['finance_qty']:
            category = 'both_quantity_diff'
        elif abs(v['fms_amount'] - v['finance_amount']) > D('.01'):
            category = 'same_qty_amount_diff'
        else:
            category = 'matched_within_cent'
        delta = v['finance_amount'] - v['fms_amount']
        signed = delta if direction == 'out' else -delta
        s = summary[(direction, category)]; s['count'] += 1
        for col in ['fms_qty', 'finance_qty', 'fms_amount', 'finance_amount']: s[col] += v[col]
        s['signed_net'] += signed
        row = {'direction': direction, 'category': category, 'business_code': doc,
               'warehouse': wh, 'material': material, **v, 'finance_minus_fms': delta,
               'signed_net': signed}
        rows.append(row)
    rows.sort(key=lambda x: abs(x['signed_net']), reverse=True)
    cols = list(dict.fromkeys(k for row in rows for k in row))
    for name, selection in [('all_documents', rows),
                            ('common_amount_errors', [r for r in rows if r['category']=='same_qty_amount_diff']),
                            ('quantity_or_missing', [r for r in rows if r['category'] in ['finance_only','fms_only','both_quantity_diff']])]:
        with (OUT / (name + '.csv')).open('w', newline='', encoding='utf-8-sig') as f:
            w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(selection)
    printable = [{'direction': k[0], 'category': k[1], **v} for k,v in summary.items()]
    dump('summary', printable)
    print(json.dumps(printable, ensure_ascii=False, default=str, indent=2))
    print('TOP_COMMON', json.dumps([r for r in rows if r['category']=='same_qty_amount_diff'][:12], ensure_ascii=False, default=str))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch', action='store_true', help='从只读数据库提取财务与 FMS 明细')
    period = parser.add_mutually_exclusive_group(required=True)
    period.add_argument('--month', help='YYYY-MM')
    period.add_argument('--start', type=date.fromisoformat, help='起始日（包含），与 --end 一起使用')
    parser.add_argument('--end', type=date.fromisoformat, help='结束日（不含）')
    parser.add_argument('--out', required=True, type=Path, help='提取及分析文件目录')
    args = parser.parse_args()
    if args.month:
        if args.end:
            parser.error('--month 不能与 --end 一起使用')
        START = date.fromisoformat(args.month + '-01')
        END = date(START.year + (START.month == 12), START.month % 12 + 1, 1)
    else:
        START, END = args.start, args.end
        if END is None or END <= START:
            parser.error('--end 必须晚于 --start')
    OUT = args.out
    OUT.mkdir(parents=True, exist_ok=True)
    if args.fetch:
        fetch()
    analyze()

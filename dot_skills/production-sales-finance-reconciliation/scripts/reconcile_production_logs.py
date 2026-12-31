"""Read-only FMS production log vs finance documents comparison."""
import argparse
import csv
import json
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path

from openpyxl import Workbook

from deliverables import date_stamp, write_narrative, write_reply
from reconciliation_db import connect
from reporting import Report, NUMBER, decimal, status, style_table

STAMP = None


def dump(name, value):
    (OUT / (name + '.json')).write_text(json.dumps(value, ensure_ascii=False, default=str, indent=2), encoding='utf-8')


def fetch():
    queries = {
        'fms': """SELECT r.business_code,r.warehouse_code,d.material_code,
          CASE WHEN r.psi_group_type IN (801,804) THEN 'in' ELSE 'out' END direction,
          CASE WHEN COUNT(d.num)=COUNT(*) THEN SUM(d.num) END qty,
          CASE WHEN COUNT(d.production_tax_cost)=COUNT(*) THEN SUM(d.production_tax_cost) END amount,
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


def add_value(group, col, value):
    if value is None:
        group[col] = None
    elif group[col] is not None:
        group[col] += value


def report_results(rows):
    labels = {"in":"P01 完工入库","out":"P02 领料出库"}
    reasons = {"finance_only":"仅财务有记录", "fms_only":"仅 FMS 有记录", "both_quantity_diff":"数量不等",
               "same_qty_amount_diff":"数量一致，金额超差", "missing_qty":"缺数量", "missing_amount":"缺单价或金额",
               "missing_dimension":"单号、仓库或物料缺失"}
    period = str(START) if END == START+timedelta(days=1) else f"{START} 至 {END - timedelta(days=1)}"
    report = Report(f"{period}  生产日志核对",
                    "按单号、仓库、物料逐组核对。数量按基本单位逐组比较，合计仅供勾稽。金额只比双方数量一致且金额齐全的组合，逐组差额绝对值超过 0.01 元记差异。")
    wb = Workbook()
    wb.active.title = "核对总览"
    detail = wb.create_sheet("差异与待核")
    detail.append(["核对项","原因","单号","仓库","物料","财务数量","FMS数量","数量差","财务金额","FMS金额","财务－FMS（元）"])
    for r in rows:
        if r["category"] not in reasons:
            continue
        values = []
        for field in ("qty","amount"):
            a,b = (r[s+"_"+field] if r[s+"_rows"] else None for s in ("finance","fms"))
            values.extend([a,b,a-b if None not in (a,b) and r["category"] != "missing_dimension" else None])
        detail.append([labels[r["direction"]],reasons[r["category"]],str(r["business_code"] or ""),r["warehouse"],r["material"],*values])
    style_table(detail,[20,26,29,14,26,20,20,17,20,20,19],freeze=2,formats={i:NUMBER for i in range(6,12)})
    for direction, name in labels.items():
        group = [r for r in rows if r["direction"] == direction]
        for field, metric in (("qty","数量"), ("amount","金额")):
            valid = {"matched_within_cent","same_qty_amount_diff"}
            if field == "qty":
                valid.update(("both_quantity_diff","missing_amount"))
            comparable = [r for r in group if r["category"] in valid]
            errors = [r for r in comparable if r["category"] == ("both_quantity_diff" if field == "qty" else "same_qty_amount_diff")]
            pending = [r for r in group if r["category"] not in valid]
            missing = sum(r["category"].startswith("missing") for r in pending)
            left,right = (sum(r[side+"_"+field] for r in comparable) if comparable else None for side in ("finance","fms"))
            result = status(len(comparable), len(errors), len(pending), missing)
            note = f"可比 {len(comparable):,} 组，差异 {len(errors)} 组，待核 {len(pending)} 组"
            if errors or pending:
                sample = (errors or pending)[0]
                note += f"。{reasons[sample['category']]}，见 {sample['business_code'] or sample['material']}"
            report.add(f"{name} · {metric}",result,"财务 / FMS",left,right,left-right if comparable else None,
                       note, "差异与待核" if pending or errors else "all_documents.csv")
    for item, step in (("生产凭证","按有效策略复算并核对凭证分录。"),("委外加工费","按完工明细和委托方核对委外报价。"),
                       ("投入与完工","按完整费用期间比较领料、人工、制费及委外费用。")):
        report.add(item,"未执行",note=step)
    report.excel(wb.active)
    report.markdown(OUT/"核对摘要.md")
    stamp = date_stamp(None, STAMP)
    from deliverables import save as save_book
    save_book(wb, OUT/"生产日志核对.xlsx", stamp)
    single_month = END == date(START.year + (START.month == 12), START.month % 12 + 1, 1)
    month = START.strftime("%Y-%m") if single_month else period
    meta = [("账期", period), ("核对范围", "P01 完工入库、P02 领料出库，按单号、仓库、物料逐组核对"),
            ("报告日期", f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}")]
    attention = [f"- {row[0]}（{row[1]}）：{row[6] or row[2]}" for row in report.ordered()
                 if row[1] not in ("一致", "暂核一致", "无可比记录")]
    sections = [("需关注项", attention)] if attention else None
    write_narrative(report, OUT/"核对报告.md", meta=meta, sections=sections)
    write_reply(report, OUT/"钉钉回复.txt", month, "生产日志", tab="核对总览")
    print(report.headline(), OUT/"生产日志核对.xlsx")


def analyze():
    data = {name: json.loads((OUT / (name + '.json')).read_text(encoding='utf-8'))
            for name in ['fms', 'finance_in', 'finance_out']}
    a = defaultdict(lambda: {'fms_qty': D(0), 'fms_amount': D(0), 'finance_qty': D(0),
                             'finance_amount': D(0), 'finance_base_qty': D(0),
                             'finance_rows': 0, 'fms_rows': 0})
    for x in data['fms']:
        v = a[(x['direction'], x['business_code'], x['warehouse_code'], x['material_code'])]
        add_value(v,'fms_qty',decimal(x['qty']))
        add_value(v,'fms_amount',decimal(x['amount']))
        v['fms_rows'] += 1
    for name, direction in [('finance_in', 'in'), ('finance_out', 'out')]:
        for x in data[name]:
            v = a[(direction, x['business_code'], x['warehouse_code'], x['material_code'])]
            qty = decimal(x['base_qty'] if direction == 'out' else x['qty'])
            price = decimal(x['cost_price'])
            add_value(v,'finance_qty',qty)
            add_value(v,'finance_amount',qty*price if None not in (qty,price) else None)
            v['finance_rows'] += 1
            if direction == "out":
                add_value(v,'finance_base_qty',qty)
    summary = defaultdict(lambda: {'count': 0, 'fms_qty': D(0), 'finance_qty': D(0),
                                   'fms_amount': D(0), 'finance_amount': D(0), 'signed_net': D(0)})
    rows = []
    for key, v in a.items():
        direction, doc, wh, material = key
        if not v['fms_rows']:
            category = 'finance_only'
        elif not v['finance_rows']:
            category = 'fms_only'
        elif not all((doc,wh,material)):
            category = 'missing_dimension'
        elif None in (v['fms_qty'],v['finance_qty']):
            category = 'missing_qty'
        elif v['fms_qty'] != v['finance_qty']:
            category = 'both_quantity_diff'
        elif None in (v['fms_amount'],v['finance_amount']):
            category = 'missing_amount'
        elif abs(v['fms_amount'] - v['finance_amount']) > D('.01'):
            category = 'same_qty_amount_diff'
        else:
            category = 'matched_within_cent'
        for side in ("finance","fms"):
            if not v[side+"_rows"]:
                v[side+"_qty"] = v[side+"_amount"] = None
        delta = None if None in (v['finance_amount'],v['fms_amount']) or category=="missing_dimension" else v['finance_amount'] - v['fms_amount']
        signed = delta if direction == 'out' or delta is None else -delta
        s = summary[(direction, category)]; s['count'] += 1
        for col in ['fms_qty', 'finance_qty', 'fms_amount', 'finance_amount']:
            add_value(s,col,v[col])
        add_value(s,'signed_net',signed)
        row = {'direction': direction, 'category': category, 'business_code': doc,
               'warehouse': wh, 'material': material, **v, 'finance_minus_fms': delta,
               'signed_net': signed}
        rows.append(row)
    rows.sort(key=lambda x: abs(x['signed_net'] or 0), reverse=True)
    cols = list(dict.fromkeys(k for row in rows for k in row))
    for name, selection in [('all_documents', rows),
                            ('common_amount_errors', [r for r in rows if r['category']=='same_qty_amount_diff']),
                            ('quantity_or_missing', [r for r in rows if r['category'] in ['finance_only','fms_only','both_quantity_diff','missing_dimension','missing_amount','missing_qty']])]:
        with (OUT / (name + '.csv')).open('w', newline='', encoding='utf-8-sig') as f:
            w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(selection)
    printable = [{'direction': k[0], 'category': k[1], **v} for k,v in summary.items()]
    dump('summary', printable)
    report_results(rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch', action='store_true', help='从只读数据库提取财务与 FMS 明细')
    period = parser.add_mutually_exclusive_group(required=True)
    period.add_argument('--month', help='YYYY-MM')
    period.add_argument('--start', type=date.fromisoformat, help='起始日（包含），与 --end 一起使用')
    parser.add_argument('--end', type=date.fromisoformat, help='结束日（不含）')
    parser.add_argument('--out', required=True, type=Path, help='提取及分析文件目录')
    parser.add_argument('--stamp', help='报告日期 YYYYMMDD，默认取今天')
    args = parser.parse_args()
    if args.stamp and (len(args.stamp) != 8 or not args.stamp.isdigit()):
        parser.error('--stamp 需为 YYYYMMDD')
    STAMP = args.stamp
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

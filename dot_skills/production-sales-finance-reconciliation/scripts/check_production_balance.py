"""生产成本规则 10、11。按已确认的同范围工厂与区域集合核对。"""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from check_cost_rules import ROOTS, balance, export_csv, export_rule9_excel
from check_factory_rules import write_csv
from reconciliation_db import connect
from reporting import Report

IMC = """
SELECT order_type, district, warehouse_code, goods_code material_code,
       CASE WHEN order_type=57 THEN income_amount ELSE delivery_amount END amount
FROM erp_cost.district_inventory_cost_details
WHERE accounting_organization=2 AND calculation_month=%s AND order_type IN (57,166)
"""
DIRECT = """
SELECT d.material_code, d.pick_material_cost amount, d.send_warehouse_code warehouse_code
FROM erp_cost.produce_cost_detail p
JOIN erp_cost.produce_cost_detail d ON d.parent_id=p.cost_detail_id AND d.calc_month=p.calc_month
WHERE p.calc_month=%s AND p.parent_id='root' AND p.product_type=1
"""
FEES = ('labor_cost', 'workshop_cost', 'outside_cost')


def total(rows, field):
    values = [r[field] for r in rows]
    if not values or None in values:
        return None
    return sum((Decimal(str(x)) for x in values), Decimal(0))


def difference(a,b):
    return None if a is None or b is None else a-b


def cents(value):
    return None if value is None else value.quantize(Decimal('.01'), rounding=ROUND_HALF_UP)


def compare(month, factories, districts, roots, stock, picks, rules, confirmed, out, stamp=None):
    report = Report(month+' 生产成本核对', '核算组织 2，区域 '+','.join(map(str,districts))+
                    '，工厂 '+','.join(factories)+'。整组核对，金额单位为元。原差额和按分差额分别保留。')
    main = [r for r in roots if r['product_type']==1]
    fees = [total(main,k) for k in FEES]
    receive = [r for r in stock if r['order_type']==57]
    issue = [r for r in stock if r['order_type']==166]
    shared = []
    if not confirmed:
        shared.append('工厂与区域范围或计价进度未确认')
    if set(factories) != {r['factory_code'] for r in main}:
        shared.append('工厂缺主产品')
    if set(districts) != {r['district'] for r in stock}:
        shared.append('区域缺核算记录')
    ids = Counter(r['cost_detail_id'] for r in roots)
    if any(not r['cost_detail_id'] or ids[r['cost_detail_id']] != 1 or r['status']!=20 for r in main):
        shared.append('主产品根行重复、缺编号或未计算')
    if 9 in rules:
        results = balance(roots)
        export_csv(out/'rule9.csv',results)
        export_csv(out/'rule9_roots.csv',roots)
        for row in results:
            state = {'DIFF':'有差异','MATCH':'一致','REVIEW':'待核'}[row['status']]
            note = row['issues'] or ('原值有尾差，按分为零' if row['diff'] and not row['diff_2dp'] else '按工厂核对')
            report.add('9 实际还原 '+str(row['factory']),state,'还原产出 / 还原投入',
                       row['left'],row['right'],row['diff'],note,'rule9.csv')
        for factory in set(factories)-{r['factory'] for r in results}:
            report.add('9 实际还原 '+factory,'无可比记录',note='本月没有根行')
    if 10 in rules:
        income, material = total(receive,'amount'), total(issue,'amount')
        inputs = None if None in [material,*fees] else material+sum(fees)
        delta = difference(income,inputs)
        reasons = shared.copy()
        if delta is None:
            reasons.append('缺完工、领料或本级费用')
        state = '待核' if reasons else '有差异' if delta else '一致'
        note = '，'.join(reasons) or ('原值有尾差，按分为零' if delta and not cents(delta) else '完工减领料和本级费用')
        fields = ['月份','人工费','制造费用','委外加工费','存货领料成本','投入合计','存货完工入库金额','产出减投入','差额（元，保留两位）','结论','说明']
        row = [month,*fees,material,inputs,income,delta,cents(delta),state,note]
        write_csv(out/'规则10存货平衡.csv',[dict(zip(fields,row))],fields)
        report.add('10 存货投入产出',state,'存货完工 / 存货领料及本级费用',income,inputs,delta,note,'规则10存货平衡.csv')
    if 11 in rules:
        source_counts = Counter((r["factory_code"],r["source_id"]) for r in main)
        for code,label,a,b,field in [('11A','领料',issue,picks,'amount'),('11B','完工',receive,roots,'total_cost')]:
            reasons = shared.copy()
            relevant = main if code=='11A' else roots
            if any(r['reduce_status']!=10 or r['status']!=20 or not r['cost_detail_id']
                   or ids[r['cost_detail_id']]!=1 for r in relevant):
                reasons.append('还原状态或根行编号异常')
            if code=='11B' and any(r['product_type'] not in (1,2) or not r['source_id']
                                   or source_counts[r['factory_code'],r['source_id']]!=1 for r in roots):
                reasons.append('主副产品关联异常')
            if code=='11A' and any(not r['children'] or r['children']!=r['priced'] for r in main):
                reasons.append('直接领料行或金额不全')
            if code=='11A' and total(main,'picks') != total(picks,'amount'):
                reasons.append('直接领料与根行归集不符')
            grouped = defaultdict(lambda:[[],[]])
            for i, rows in enumerate((a,b)):
                for r in rows:
                    key = (r.get('warehouse_code') if code=='11B' else '', r['material_code'])
                    grouped[key][i].append(r)
            details = []
            for (wh,mat),(left,right) in sorted(grouped.items(),key=lambda x:str(x[0])):
                x,y = total(left,'amount'),total(right,field)
                diff = difference(x,y)
                why = ('仅实际还原有记录' if not left else '仅存货有记录' if not right else
                       '缺金额' if diff is None else '缺维度' if not mat or (code=='11B' and not wh) else '')
                state = '待核' if why or reasons else '有差异' if diff else '一致'
                details.append(dict(完工仓编码=wh,物料编码=mat,存货金额=x,还原金额=y,存货减还原=diff,
                                    按分差额=cents(diff),结论=state,说明=why or '，'.join(reasons)))
            file = '规则'+code+label+'对比.csv'
            fields = (['完工仓编码'] if code=='11B' else [])+['物料编码','存货金额','还原金额','存货减还原','按分差额','结论','说明']
            write_csv(out/file,details,fields)
            x,y = total(a,'amount'),total(b,field)
            diff = difference(x,y)
            counts = Counter(r['结论'] for r in details)
            state = '待核' if reasons or diff is None else '有差异' if counts['有差异'] else '待核' if counts['待核'] else '一致'
            note = f"明细差异 {counts['有差异']} 组，待核 {counts['待核']} 组。"+'，'.join(reasons)
            if counts['有差异']:
                note += f"按分仍有差异 {sum(r['结论']=='有差异' and r['按分差额']!=0 for r in details)} 组。"
            if counts['待核']:
                note += '合计含待核范围，仅供定位。'
            if not details:
                note += '双方无可比记录。'
            report.add(code+' '+label+'成本',state,'存货 / 实际还原',x,y,diff,note,file)
    report.markdown(out/'核对摘要.md')
    rule9_xlsx = export_rule9_excel(out, month, factories, stamp=stamp) if 9 in rules else None
    from deliverables import date_stamp, merge_reports, month_label, write_deliverables
    from cost_rules_output import rule9_report, render_rule9_report
    from production_balance_output import render_rule10, render_rule11
    executed = []
    if 9 in rules and (out/'rule9.csv').exists():
        executed.append(9)
    if 10 in rules and (out/'规则10存货平衡.csv').exists():
        executed.append(10)
    if 11 in rules and (out/'规则11A领料对比.csv').exists() and (out/'规则11B完工对比.csv').exists():
        executed.append(11)
    if len(executed) == 1:
        if executed[0] == 9:
            render_rule9_report(out, month, factories)
        elif executed[0] == 10:
            render_rule10(out, out_dir=out, stamp=stamp)
        else:
            render_rule11(out, out_dir=out, stamp=stamp)
    elif len(executed) > 1:
        reports, files = [], []
        if 9 in executed:
            reports.append(rule9_report(out, month, factories))
            files.append(Path(rule9_xlsx).name)
        if 10 in executed:
            result = render_rule10(out, out_dir=out, stamp=stamp, deliver=False)
            reports.append(result['report_obj'])
            files.append(Path(result['xlsx']).name)
        if 11 in executed:
            result = render_rule11(out, out_dir=out, stamp=stamp, deliver=False)
            reports.append(result['report_obj'])
            files.append(Path(result['xlsx']).name)
        merged = merge_reports(f"{month_label(month)} 生产成本专项核对", report.scope, reports)
        write_deliverables(out, month, '生产成本专项核对', merged,
                           stamp=date_stamp(None, stamp), tab='各专项工作簿核对总览',
                           meta=[('核算月份', month_label(month)),
                                 ('范围', '规则 ' + '、'.join(str(code) for code in executed) + ' 联查'),
                                 ('数据文件', '规则9/10/11 明细 CSV')],
                           sections=[('结果文件', [f"- {name}" for name in files] +
                                       ['- 各专项明细分别见对应工作簿的核对总览与明细页签。'])],
                           notes=['本报告由技能内置脚本按规则9/10/11 结果 CSV 合并生成。',
                                  '规则9既有工作簿与「规则9钉钉回复.txt」同时保留；全程只读，未修改业务数据。'])
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--month',required=True)
    p.add_argument('--factory',required=True,action='append')
    p.add_argument('--district',required=True,type=int,action='append')
    p.add_argument('--rule',choices=[10,11],type=int,action='append')
    p.add_argument('--confirmed',action='store_true',help='已验证范围一致、仓库归属及当期计价完成')
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--stamp',help='输出文件名日期戳 YYYYMMDD，默认取数据查询日期')
    args=p.parse_args()
    if args.stamp and (len(args.stamp)!=8 or not args.stamp.isdigit()):
        p.error('--stamp 应为 YYYYMMDD')
    start=date.fromisoformat(args.month+'-01')
    rules=args.rule or [9,10,11]
    args.output.mkdir(parents=True,exist_ok=False)
    with closing(connect(read_timeout=600)) as db, db.cursor() as cur:
        def read(sql,param):
            cur.execute(sql,(param,))
            return list(cur.fetchall())
        roots=[r for r in read(ROOTS,start) if r['factory_code'] in args.factory]
        try:
            stock=[r for r in read(IMC,args.month) if r['district'] in args.district]
        except Exception:
            if 9 in rules:
                compare(args.month,args.factory,args.district,roots,[],[],[9],False,args.output,args.stamp)
            raise
        picks=[]
        if 11 in rules:
            marks=','.join(['%s']*len(args.factory))
            try:
                cur.execute(DIRECT+' AND p.factory_code IN ('+marks+')',(start,*args.factory))
                picks=list(cur.fetchall())
            except Exception:
                compare(args.month,args.factory,args.district,roots,stock,[],[r for r in rules if r!=11],args.confirmed,args.output,args.stamp)
                raise
    compare(args.month,args.factory,args.district,roots,stock,picks,rules,args.confirmed,args.output,args.stamp)


if __name__=='__main__':
    main()

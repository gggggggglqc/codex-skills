"""工厂规则 8、9：领料取价、生产投入产出。仅用只读快照，按完整月执行。"""
import argparse
import csv
import json
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from check_factory_rules import Query, fetch, write_csv
from reconciliation_db import connect
from reporting import Report, VERSION, status

ROOTS = """
SELECT r.factory_code, r.warehouse_code, r.source_id, r.cost_detail_id, r.material_code,
       r.product_type, r.status, r.reduce_status, r.total_cost, r.labor_cost,
       r.workshop_cost, r.outside_cost, COUNT(d.cost_detail_id) children,
       COUNT(d.pick_material_cost) priced, SUM(d.pick_material_cost) picks
FROM erp_cost.produce_cost_detail r
LEFT JOIN erp_cost.produce_cost_detail d ON d.parent_id=r.cost_detail_id AND d.calc_month=r.calc_month
WHERE r.parent_id='root' AND r.calc_month=%s
GROUP BY r.factory_code,r.warehouse_code,r.source_id,r.cost_detail_id,r.material_code,
         r.product_type,r.status,r.reduce_status,r.total_cost,r.labor_cost,r.workshop_cost,r.outside_cost
"""
FINANCE = """
SELECT h.factory_code,h.emit_warehouse_code wh,d.material_code,d.detail_id row_id,
       h.take_material_order_id doc,d.base_unit_apply_num qty,d.cost_price price,d.cost_source src
FROM erp_iom.finance_take_material h
JOIN erp_iom.finance_take_material_detail d ON h.finance_take_material_id=d.finance_take_material_id
WHERE h.billing_time >= %s AND h.billing_time < %s
"""
BUSINESS = """
SELECT h.factory_code,h.warehouse_code wh,d.material_code,d.detail_id row_id,
       h.material_order_id doc,d.cost_price price,d.cost_source src
FROM erp_iom.take_material_stock_order h
JOIN erp_iom.take_material_stock_order_detail d ON d.stock_order_id=h.stock_order_id
WHERE h.billing_time >= %s AND h.billing_time < %s
"""
PICKS = """
SELECT p.factory_code,d.send_warehouse_code wh,d.material_code,d.cost_detail_id row_id,
       p.cost_detail_id doc,d.pick_num qty,d.stock_cost_price price,d.pick_material_cost amount,
       p.status,p.reduce_status
FROM erp_cost.produce_cost_detail p JOIN erp_cost.produce_cost_detail d
  ON d.parent_id=p.cost_detail_id AND d.calc_month=p.calc_month
WHERE p.calc_month=%s AND p.parent_id='root'
"""
IMC = """
SELECT id row_id,goods_code material_code,district,accounting_organization org,
       cost_source src,delivery_unit_price price,delivery_num qty,delivery_amount amount
FROM erp_cost.district_inventory_cost_details
WHERE calculation_month=%s AND order_type=166
"""
PRICES = """
SELECT goods_code material_code,district,accounting_organization org,calculation_month m,
       cost_price,delivery_cost_price
FROM erp_cost.district_stock_cost WHERE calculation_month IN (%s,%s)
AND goods_code IN ({codes})
"""
WAREHOUSES = "SELECT warehouse_code wh,district,accounting_organization org FROM oms_product.warehouse"
CENT = Decimal('0.01')
MICRO = Decimal('0.000001')


# 字段顺序与导出的明细一致。相同字段在三张表里的业务含义不同。
HEADERS = {
    'rule8': {
        'side': '核对来源', 'factory': '工厂编码', 'warehouse': '发料仓编码',
        'material': '物料编码', 'district': '区域编码', 'org': '核算组织编码',
        'doc': '领料单号或生产成本根行编号', 'row_id': '明细编号',
        'source': '实际成本来源编码', 'expected_source': '应取成本来源编码',
        'qty': '领用数量', 'amount': '领用金额（元）', 'left': '实际单价（元）',
        'right': '应取单价（元）', 'diff': '单价差额（实际减应取）',
        'diff_2dp': '单价差额（保留两位小数）', 'status': '核对结论', 'issues': '差异或待核原因',
    },
    'rule9': {
        'factory': '工厂编码', 'main': '主产品产出成本', 'coproduct': '副产品产出成本',
        'picks': '直接领料成本', 'labor': '人工费', 'workshop': '制造费用', 'outside': '委外加工费',
        'left': '产出合计', 'right': '投入合计', 'diff': '差额（产出减投入）',
        'diff_2dp': '差额（保留两位小数）', 'status': '核对结论', 'issues': '差异或待核原因',
    },
    'rule9_roots': {
        'factory_code': '工厂编码', 'warehouse_code': '完工仓编码', 'source_id': '来源编号',
        'cost_detail_id': '成本明细编号', 'material_code': '物料编码', 'product_type': '产品类型',
        'status': '成本计算状态', 'reduce_status': '成本还原状态', 'total_cost': '生产总成本',
        'labor_cost': '人工费', 'workshop_cost': '制造费用', 'outside_cost': '委外加工费',
        'children': '直接领料行数', 'priced': '已有领料金额的行数', 'picks': '直接领料成本',
        'source': '数据来源',
    },
}


def export_csv(path, rows):
    headers = HEADERS[path.stem]
    translated = ({headers[key]: value for key, value in row.items()} for row in rows)
    write_csv(path, translated, list(headers.values()))


def result(left, right, issues):
    diff = left-right if left is not None and right is not None else None
    cents = None if diff is None else diff.quantize(CENT, rounding=ROUND_HALF_UP)
    state = 'REVIEW' if issues or diff is None else 'DIFF' if diff else 'MATCH'
    return dict(left=left, right=right, diff=diff, diff_2dp=cents, status=state, issues=';'.join(sorted(issues)))


def balance(rows):
    groups = defaultdict(list)
    ids = Counter(r['cost_detail_id'] for r in rows)
    for r in rows:
        groups[r['factory_code']].append(r)
    out = []
    for factory, items in groups.items():
        issues = set()
        main = [r for r in items if r['product_type'] == 1]
        co = [r for r in items if r['product_type'] == 2]
        if not factory or not main or len(main)+len(co) != len(items):
            issues.add('工厂或产出类型异常')
        sources = Counter(r['source_id'] for r in main)
        for r in items:
            if not r['source_id'] or sources[r['source_id']] != 1:
                issues.add('主副产品来源未唯一关联')
            if not r['cost_detail_id'] or ids[r['cost_detail_id']] != 1:
                issues.add('根行ID异常')
            if r['status'] != 20 or r['reduce_status'] != 10:
                issues.add('计算或还原未完成')
            if r['children'] != r['priced'] or (r['product_type'] == 1 and not r['children']):
                issues.add('缺直接领用行或领用金额')
            if r['product_type'] == 2 and r['children']:
                issues.add('副产品有直接下级')
        def total(records, field):
            if any(r[field] is None for r in records):
                issues.add('缺'+field)
                return None
            return sum((Decimal(str(r[field])) for r in records),Decimal(0))
        output = [total(main,'total_cost'),total(co,'total_cost')]
        inputs = [total(main,k) for k in ('picks','labor_cost','workshop_cost','outside_cost')]
        out.append(dict(factory=factory, main=output[0], coproduct=output[1], picks=inputs[0],
                        labor=inputs[1], workshop=inputs[2], outside=inputs[3],
                        **result(None if None in output else sum(output),None if None in inputs else sum(inputs),issues)))
    return out


def flags(path, month):
    mapping = {}
    if path:
        with path.open(encoding='utf-8-sig',newline='') as f:
            for r in csv.DictReader(f):
                key = (r['factory_code'],r['material_code'])
                if r['month'] != month or not all(key) or key in mapping or r['is_sprue'] not in ('是','否'):
                    raise ValueError('水口清单月份、主键或标识错误')
                mapping[key] = r['is_sprue']=='是'
    return mapping


def pricing(data, month, config, source):
    warehouses, prices = defaultdict(list), defaultdict(list)
    for r in data['wh']:
        warehouses[r['wh']].append((r['district'],r['org']))
    for r in data['prices']:
        prices[r['material_code'],r['district'],r['org'],r['m']].append(r)
    prev = (date.fromisoformat(month+'-01')-timedelta(days=1)).isoformat()[:7]
    out, expected_imc = [], defaultdict(set)
    scope = defaultdict(set)
    for side in ('finance','picks','business','imc'):
        ids = Counter(r['row_id'] for r in data[side])
        for r in data[side]:
            code, wh, factory = r['material_code'],r.get('wh'),r.get('factory_code')
            issues = set()
            if not r['row_id'] or ids[r['row_id']] != 1:
                issues.add('明细ID异常')
            if side == 'imc':
                area = r['district'],r['org']
                targets = expected_imc[(code,)+area]
                candidates = {p for s,p in targets if s==r['src']}
                expected = next(iter(candidates)) if len(candidates)==1 else None
                if expected is None:
                    issues.add('无对应财务领料或来源不匹配')
                src = r['src']
                scope[('区域',code,area,src)].add('imc')
            else:
                area = warehouses[wh][0] if len(warehouses[wh])==1 else (None,None)
                sprue = config.get((factory,code))
                if sprue is None:
                    issues.add('缺当期工厂物料标识')
                src = source if sprue else 4 if sprue is False else None
                if src is None:
                    issues.add('待确认成本来源')
                matches = prices[(code,)+area+(prev if sprue else month,)]
                expected = None
                if len(matches)>1:
                    issues.add('存货价重复')
                elif sprue:
                    expected = (matches[0]['cost_price'] if matches else None) or Decimal(0)
                elif sprue is False and matches:
                    expected = matches[0]['delivery_cost_price']
                if side == 'finance':
                    expected_imc[(code,)+area].add((src,expected))
                    scope[('区域',code,area,src)].add('finance')
                if side!='business':
                    scope[('工厂',code,(factory,wh),None)].add(side)
                if side in ('business','finance'):
                    scope[('关联单据',code,(factory,wh,r['doc']),None)].add(side)
                if side=='picks' and (r['status']!=20 or r['reduce_status']!=10):
                    issues.add('计算或还原未完成')
            if not all(area):
                issues.add('区域或组织缺失')
                expected=None
            if r['price'] is None or expected is None:
                issues.add('单价缺失')
            check = result(r['price'],expected,issues)
            errors=[]
            if side!='picks' and src is not None and r['src']!=src:
                errors.append('来源不符')
            if side in ('picks','imc'):
                if None in (r['qty'],r['amount'],r['price']):
                    check['status']='REVIEW'
                    errors.append('金额或数量缺失')
                elif (r['qty']*r['price']).quantize(MICRO,rounding=ROUND_HALF_UP)!=r['amount']:
                    errors.append('金额不符')
            if errors:
                if check['status']!='REVIEW':
                    check['status']='DIFF'
                check['issues']=';'.join(filter(None,[check['issues']]+errors))
            out.append(dict(side=side,factory=factory,warehouse=wh,material=code,district=area[0],
                            org=area[1],doc=r.get('doc'),row_id=r['row_id'],source=r.get('src'),
                            expected_source=src,qty=r.get('qty'),amount=r.get('amount'),**check))
    for (kind,code,key,src),seen in scope.items():
        if len(seen)<2:
            out.append(dict(side=kind,material=code,expected_source=src,
                            **result(None,None,{str(key)+'仅有'+','.join(seen)})))
    return out


def run(db, args, rule, start, end):
    def read(name,sql,*params):
        return fetch(db,[Query(name,sql,params)])
    if rule==9:
        rows=read('roots',ROOTS,start)
        export_csv(args.output/'rule9_roots.csv', rows)
        return balance(rows)
    prev=(start-timedelta(days=1)).isoformat()[:7]
    data={'finance':read('finance',FINANCE,start,end),'picks':read('picks',PICKS,start),
          'business':read('business',BUSINESS,start,end),'imc':read('imc',IMC,args.month)}
    codes=sorted({r['material_code'] for rows in data.values() for r in rows if r['material_code']})
    data.update(wh=read('wh',WAREHOUSES),prices=[])
    for i in range(0,len(codes),500):
        batch=codes[i:i+500]
        sql=PRICES.format(codes=','.join(['%s']*len(batch)))
        data['prices'].extend(read('prices',sql,args.month,prev,*batch))
    return pricing(data,args.month,flags(args.water_flags,args.month),args.water_source)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--month',required=True)
    parser.add_argument('--rule',type=int,choices=(8,9),action='append')
    parser.add_argument('--water-flags',type=Path)
    parser.add_argument('--water-source',type=int)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.water_source==4:
        parser.error('上月结存价来源不能是计价方法核算')
    start=date.fromisoformat(args.month+'-01')
    end=(start+timedelta(days=32)).replace(day=1)
    args.output.mkdir(parents=True,exist_ok=False)
    report=Report(args.month+' 生产成本专项','全月、所有工厂。规则8按来源逐行核价，不汇总单价；规则9按工厂核金额，保留原差与分位差。')
    summary={'month':args.month,'version':VERSION,'rules':[]}
    failed=False
    for rule in sorted(set(args.rule or [8,9])):
        title='8 领料取价' if rule==8 else '9 生产投入产出'
        try:
            with closing(connect(read_timeout=600)) as db:
                rows=run(db,args,rule,start,end)
            file=f'rule{rule}.csv'
            export_csv(args.output/file, rows)
            counts=Counter(r['status'] for r in rows)
            state=status(len(rows),counts['DIFF'],counts['REVIEW'])
            note=f"一致 {counts['MATCH']}，差异 {counts['DIFF']}，待核 {counts['REVIEW']}"
            if rule==9:
                note+=f"，按分仍有差异 {sum(r['status']=='DIFF' and r['diff_2dp']!=0 for r in rows)}"
            report.add(title,state,'实际单价 / 规则单价' if rule==8 else '主副产品 / 直接领料及本级费用',note=note,detail=file)
            summary['rules'].append(dict(rule=rule,state=state,counts=counts))
        except Exception as e:
            failed=True
            report.add(title,'取数失败',note=type(e).__name__)
            summary['rules'].append(dict(rule=rule,state='ERROR',error_type=type(e).__name__))
    report.markdown(args.output/'核对摘要.md')
    (args.output/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False))
    return int(failed)


if __name__=='__main__':
    raise SystemExit(main())

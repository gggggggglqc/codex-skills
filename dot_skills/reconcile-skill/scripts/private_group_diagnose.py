"""补查做原因提示，不修改当期对账数量。"""
from collections import defaultdict
from decimal import Decimal
from fms_source_reconcile import SOURCE_TABLES
from group_snapshot import connect, module, period


def probe_fms(conn,kind,codes):
    found=defaultdict(list)
    for idx,table in enumerate(SOURCE_TABLES[kind]):
        key='r.business_code'
        sku='r.goods_code'
        join=''
        if kind.startswith('other_'):
            sku='d.code' if idx else 'd.sku_code'
            join=f'JOIN fms_cost.{table}_detail d ON d.stock_id=r.id'
        elif kind=='purchase':
            key='r.stock_order_code' if idx else 'r.business_no'
            sku='d.goods_code'
            join=f'JOIN fms_cost.{table}_detail d ON d.business_no=r.business_no'
        for n in range(0,len(codes),1000):
            batch=codes[n:n+1000]
            query=f"""SELECT DISTINCT {key} AS ref, {sku} AS sku, r.business_date AS dt,
                      r.psi_group_type AS grp FROM fms_cost.{table} r {join}
                      WHERE {key} IN ({','.join(['%s']*len(batch))})"""
            with conn.cursor() as cur:
                cur.execute(query,batch)
                for x in cur.fetchall():
                    found[str(x['ref']),str(x['sku'])].append(
                        (str(x['dt'] or '')[:10],('产销' if idx else '普通')+str(x['grp'])))
    return found


def stock_fields(conn,codes):
    found=defaultdict(list)
    for n in range(0,len(codes),1000):
        batch=codes[n:n+1000]
        with conn.cursor() as c:
            c.execute(f"""SELECT h.stock_order_code AS ref,d.goods_code AS sku,h.order_type AS typ,
               h.reason AS reason, SUM(d.arrive_num+d.arrive_defective_num) AS arrived,
               SUM(d.actual_num+d.defective_actual_num) AS actual
               FROM erp_iom.stock_order h JOIN erp_iom.stock_order_detail d
               ON h.stock_order_code=d.stock_order_code
               WHERE h.stock_order_code IN ({','.join(['%s']*len(batch))})
               GROUP BY 1,2,3,4""",batch)
            for row in c.fetchall():
                found[str(row['ref']),str(row['sku'])].append(row)
    return found


def diagnose(kind,month,rows):
    start,end=period(month)
    m=module(kind)
    describe=getattr(m,'describe_'+kind+'_failure',None) or getattr(m,'describe_failure',None)
    missing=sorted({r['code'] for r in rows if r['fms'] is not None and r['iom'] is None})
    absent=sorted({r['code'] for r in rows if r['iom'] is not None and r['fms'] is None and r['diff'] is not None})
    stock=sorted({r['code'] for r in rows if r['iom'] is not None}) if kind in ('purchase','other_in','other_out') else []
    if not (missing or absent or stock):
        return
    with connect() as conn:
        if kind=='sales_outbound':
            zero_sales(conn,month,rows)
        only_fms=sorted({r['code'] for r in rows if r['reason']=='仅FMS'})
        meta=m.fetch_iom_order_meta(conn,only_fms) if only_fms else {}
        found=probe_fms(conn,kind,absent)
        attrs=stock_fields(conn,stock)
    for r in rows:
        code=r['code']
        key=code,r['sku']
        if r['reason']=='仅FMS':
            msg=describe(code,r['fms'],Decimal(0),meta,start,end)
            r['evidence']+='；'+msg
            if '未命中当前时间范围' in msg and '1970-01-01' not in msg:
                r['reason']='跨期间候选'
            elif '默认值' in msg or '状态' in msg:
                r['reason']='状态或到货时间待核'
            elif '过滤' in msg or '未命中' in msg or '归其他' in msg:
                r['reason']='范围过滤待核'
            elif code not in meta:
                r['reason']='IOM主表未匹配'
        if r['iom'] is not None and r['fms'] is None and r['diff'] is not None:
            matches=found.get(key,[])
            if matches:
                r['evidence']+='；FMS原始日志 '+ '、'.join(dt+' '+grp for dt,grp in sorted(matches)[:4])
                if r['diff']:
                    r['reason']=('跨期间候选' if all(dt and not start[:10]<=dt<=end[:10] for dt,_ in matches)
                                 else 'FMS分组或范围待核')
            else:
                r['evidence']+='；普通、产销同类原表均未匹配单号和商品'
                if r['diff']:
                    r['reason']='FMS未匹配，待查同步'
        if len(attrs.get(key,[]))==1:
            x=attrs[key][0]
            r['evidence']+=f"；IOM 类型 {x['typ']} 原因 {x['reason'] if x['reason'] is not None else '空'}，到货 {x['arrived']}，实际 {x['actual']}"
            if r['reason']=='双方数量不等' and r['fms'] in (x['arrived'],x['actual']):
                r['reason']='到货与实际口径待核'


def zero_sales(conn,month,rows):
    """销售零数量单边按商品核查发货期，不以同单其他商品替代。"""
    targets=[r for r in rows if r['reason']=='零数量单边' and r['fms'] is not None]
    codes=sorted({r['code'] for r in targets})
    found=defaultdict(list)
    for n in range(0,len(codes),500):
        batch=codes[n:n+500]
        with conn.cursor() as cur:
            cur.execute(f"""SELECT d.order_id AS ref,s.goods_code AS sku,d.warehouse_code AS wh,
                d.order_status AS status,d.warehouse_delivery_time AS dt,SUM(s.goods_num) AS qty
                FROM erp_iom.delivery_order d JOIN erp_iom.sub_delivery_order s
                ON d.delivery_order_id=s.delivery_order_id
                WHERE d.order_id IN ({','.join(['%s']*len(batch))}) GROUP BY 1,2,3,4,5""",batch)
            for row in cur.fetchall():
                found[str(row['ref']),str(row['sku'])].append(row)
    for r in targets:
        matches=found[r['code'],r['sku']]
        if not matches:
            r['evidence']+='；IOM 发货明细按单号和商品跨期未匹配'
            continue
        r['evidence']+='；IOM 同单商品 '+ '、'.join(
            f"{x['wh']} 状态{x['status']} 发货{x['dt']} 数量{x['qty']}" for x in matches[:3])
        if all(str(x['status'])=='7' and x['dt'] and str(x['dt'])[:7] not in (month,'1970-01')
               and x['wh']==r['wh'] for x in matches):
            r['evidence']+='；跨期间候选'

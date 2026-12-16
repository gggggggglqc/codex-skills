"""仓库、方向始终参与对账。缺行与合法零值分别记录。"""
import csv
import gzip
import json
from collections import defaultdict
from decimal import Decimal as D
from itertools import groupby
from operator import itemgetter

from fms_source_reconcile import FmsDataset
from group_snapshot import manifest, NAMES


def compare(kind, rows, issues, mode):
    totals = defaultdict(lambda: [D(0), D(0), 0, 0, False, False])
    blocked = {}
    for issue in issues:
        blocked[issue['order_code'],issue['goods_code'],issue['direction']] = issue
        for wh, sku in json.loads(issue['affected_pairs']):
            totals[wh,sku][4] = True
    blocked_iom = defaultdict(list)
    details = []
    count = 0
    for key, group in groupby(rows, itemgetter(0,1,2,3)):
        code, sku, direction, wh = key
        count += 1
        nums = [D(0),D(0)]
        seen = [False,False]
        bad = [False,False]
        total = totals[wh,sku]
        for row in group:
            side, q = row[4],row[5]
            seen[side] = True
            if q == '' or not (code and sku and wh and direction):
                bad[side] = True
            else:
                nums[side] += D(q)
        issue = blocked.get(key[:3])
        for side in (0,1):
            total[side] += nums[side]
            total[side+2] += int(seen[side])
            total[side+4] |= bad[side]
        if issue:
            blocked_iom[key[:3]].append((wh,None if bad[1] else nums[1]))
            total[4] = True
            continue
        diff = None if any(bad) else nums[0]-nums[1]
        if diff == 0 and all(seen):
            continue
        if any(bad):
            reason = 'IOM字段缺失' if bad[1] else 'FMS字段缺失'
        elif diff == 0:
            reason = '零数量单边'
        elif all(seen):
            reason = '双方数量不等'
        else:
            reason = '仅FMS' if seen[0] else '仅IOM'
        details.append(dict(kind=kind,code=code,sku=sku,direction=direction,wh=wh,
                            fms=nums[0] if seen[0] and not bad[0] else None,
                            iom=nums[1] if seen[1] and not bad[1] else None,diff=diff,
                            reason=reason,evidence='本期有效范围内'+('双方有记录' if all(seen) else
                            '仅FMS有记录' if seen[0] else '仅IOM有记录')))
    for (code,sku,direction), issue in blocked.items():
        warehouses = sorted({w for w,_ in json.loads(issue['affected_pairs'])})
        iom_values = blocked_iom[code,sku,direction]
        qty = sum(v for _,v in iom_values) if iom_values and all(v is not None for _,v in iom_values) else None
        extra = '；IOM '+ '、'.join(w+' '+str(v) for w,v in iom_values) if iom_values else '；本期 IOM 未匹配'
        details.append(dict(kind=kind,code=code,sku=sku,direction=direction,wh=';'.join(warehouses),
            fms=None,iom=qty,diff=None,reason=issue['decision'],evidence=issue['failure_reason']+extra))
    summary, affected = [], set()
    for (wh,sku),(f,i,nf,ni,bf,bi) in sorted(totals.items()):
        diff = None if bf or bi else f-i
        state = ('来源待确认' if diff is None else '数量不一致' if diff else
                 '记录存在性不一致' if not nf or not ni else '一致')
        if state!='一致':
            affected.add((wh,sku))
        summary.append(dict(wh=wh,sku=sku,fms=None if bf else f,iom=None if bi else i,
                            diff=diff,fkeys=nf,ikeys=ni,state=state))
    for row in details:
        row['scope'] = '汇总一致' if (row['wh'],row['sku']) not in affected and row['diff'] is not None else '汇总异常'
    if mode=='quick':
        details=[r for r in details if r['scope']=='汇总异常']
    return summary, details, count


def link(details):
    keys=defaultdict(list)
    for r in details:
        if (r['fms'] is None) != (r['iom'] is None) and r['diff']:
            keys[r['code'],r['sku'],r['direction'],abs(r['diff'])].append(r)
    for matches in keys.values():
        if len(matches)!=2:
            continue
        a,b=matches
        if (a['fms'] is None)==(b['fms'] is None) or a['diff']+b['diff']!=0:
            continue
        if a['kind']!=b['kind'] and a['wh']==b['wh']:
            label='跨类型候选'
        elif a['kind']==b['kind'] and a['wh']!=b['wh']:
            label='跨仓库候选'
        else:
            continue
        for x,y in ((a,b),(b,a)):
            x['reason']=label
            x['evidence']+=f"；{NAMES[y['kind']]} {y['wh']} 同单同商品反向差 {y['diff']}"


def analyze(root, month, kind, mode, output):
    info=manifest(root,month,kind)
    folder=root/'snapshots'/kind
    ds=FmsDataset(kind)
    try:
        db=ds.db
        db.execute('PRAGMA cache_size=-98304')
        db.execute('CREATE TABLE iom(code TEXT,sku TEXT,wh TEXT,dir TEXT,qty TEXT)')
        for source in ('common','factory','iom'):
            with gzip.open(folder/(source+'.csv.gz'),'rt',encoding='utf-8',newline='') as f:
                stream=csv.reader(f)
                if source=='iom':
                    db.executemany('INSERT INTO iom VALUES (?,?,?,?,?)',stream)
                else:
                    db.executemany('INSERT INTO candidates VALUES (?,?,?,?,?,?,?,?,?,?)',
                                   ((source,*row) for row in stream))
        ds.resolve(bulk=True)
        ds.write_audit(output/(kind+'_detail_source_audit.csv'))
        rows=db.execute('''SELECT order_code,goods_code,direction,warehouse_code,0,quantity FROM effective
                           UNION ALL SELECT code,sku,dir,wh,1,qty FROM iom ORDER BY 1,2,3,4''')
        summary,details,count=compare(kind,rows,ds.blocking_issues(),mode)
        if kind=='return_income':
            for r in details:
                if r['reason']=='仅FMS':
                    groups={g[0] for g in db.execute("SELECT psi_group_type FROM candidates WHERE order_code=? AND goods_code=?", (r['code'],r['sku']))}
                    if groups & {'167','436'}:
                        r['evidence']+='；未识别退货分组 '+','.join(sorted(groups))+'，需核满30天入账条件'
        info.update(keys=count,summary=len(summary),different=sum(r['state']!='一致' for r in summary),
                    detail=len(details),offset=sum(r['scope']=='汇总一致' for r in details),
                    conflicts=len(ds.blocking_issues()),
                    duplicates=db.execute('SELECT COUNT(*) FROM audits WHERE blocking=0').fetchone()[0])
        return info,summary,details
    finally:
        ds.close()

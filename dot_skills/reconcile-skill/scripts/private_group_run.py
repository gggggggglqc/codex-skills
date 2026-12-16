"""集团月度核对与快照复验。"""
import argparse
import csv
import json
from decimal import Decimal
from pathlib import Path
from group_snapshot import collect, manifest, digest, NAMES, period, VERSION
from group_compare import analyze, link
from group_diagnose import diagnose

def save(path, rows, fields):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fields)
        w.writeheader()
        w.writerows(rows)


def read(path):
    with path.open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))


FIELDS='kind code sku direction wh fms iom diff reason evidence scope'.split()
SUMMARY='wh sku fms iom diff fkeys ikeys state'.split()


def prepare(root, month, kind, mode, offline=False, reuse=True):
    out=root/mode
    out.mkdir(exist_ok=True)
    mark=out/(kind+'_state.json')
    cache=out/(kind+'_before_link.csv')
    data=manifest(root,month,kind)
    if reuse:
        for source in ([out,root/'full'] if mode=='quick' else [out]):
            state=source/mark.name
            if not state.exists():
                continue
            info=json.loads(state.read_text())
            if not all(info.get(k)==v for k,v in data.items()) or not (info['diagnosed'] or offline):
                continue
            if not info.get('outputs') or not all((source/f).exists() and digest(source/f)==h for f,h in info['outputs'].items()):
                continue
            rows=read(source/cache.name)
            if source!=out:
                import shutil
                for suffix in ['_summary.csv','_detail_source_audit.csv']:
                    shutil.copyfile(source/(kind+suffix),out/(kind+suffix))
                rows=[r for r in rows if r['scope']=='汇总异常']
                info.update(offset=0,detail=len(rows))
                save(cache,rows,FIELDS)
                info['outputs'][cache.name]=digest(cache)
                mark.write_text(json.dumps(info,indent=2))
            for r in rows:
                for k in ['fms','iom','diff']:
                    r[k]=Decimal(r[k]) if r[k] else None
            return info,rows
    mark.unlink(missing_ok=True)
    info,summary,rows=analyze(root,month,kind,mode,out)
    save(out/(kind+'_summary.csv'),summary,SUMMARY)
    if not offline:
        diagnose(kind,month,rows)
    info['diagnosed']=not offline
    save(cache,rows,FIELDS)
    info['outputs']={p.name:digest(p) for p in (cache,out/(kind+'_summary.csv'),out/(kind+'_detail_source_audit.csv'))}
    mark.write_text(json.dumps(info,indent=2))
    print(kind,info['keys'],info['different'],len(rows),flush=True)
    return info,rows


def previous_delta(previous, month, mode, details, out):
    idx=lambda r:tuple(r[k] for k in ('kind','code','sku','direction','wh'))
    meta=json.loads((previous/'batch.json').read_text())
    if (meta['month'],meta['mode'],meta['version']) != (month,mode,VERSION):
        raise ValueError('仅可与同期间、模式及版本的完整批次对比')
    old={idx(r):r for k in NAMES for r in read(previous/(k+'_detail.csv'))}
    changes=[]
    for r in details:
        was=old.pop(idx(r),None)
        changes.append(dict(r,change='持续' if was else '新增',prior=was['diff'] if was else None))
    changes.extend(dict(r,change='本次未再出现',prior=r['diff'],diff=None) for r in old.values())
    save(out/'批次变化.csv',changes,FIELDS+['prior','change'])


def execute():
    p=argparse.ArgumentParser(description='集团 FMS 与 IOM 六类月度数量核对')
    p.add_argument('--month',required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--mode',choices=['quick','full'],default='full')
    p.add_argument('--previous',type=Path,help='上一次同版本同模式的完整结果目录')
    group=p.add_mutually_exclusive_group()
    group.add_argument('--resume',action='store_true',help='只补取未成功的类型')
    group.add_argument('--refresh',choices=NAMES,help='仅重新取指定类型')
    group.add_argument('--offline',action='store_true',help='只读现有快照，未缓存的补查不联网')
    p.add_argument('--days',type=int,default=1,help='销售每批天数')
    args=p.parse_args()
    period(args.month)
    root=args.output.resolve()
    out=root/args.mode
    if args.previous and args.previous.resolve()==out:
        p.error('基准批次与输出不能相同')
    if args.days<1:
        p.error('分批天数必须大于零')
    if not args.offline:
        if args.refresh:
            for k in NAMES:
                if k!=args.refresh:
                    manifest(root,args.month,k)
        elif not args.resume and (root/'snapshots').exists():
            p.error('该目录已有快照，请另选目录或使用 --resume / --refresh / --offline')
        if args.resume:
            for k in NAMES:
                if (root/'snapshots'/k/'done.json').exists():
                    data=json.loads((root/'snapshots'/k/'done.json').read_text())
                    if data['month']!=args.month:
                        p.error('已有其他账期，请另选目录')
        collect(root,args.month,[args.refresh] if args.refresh else NAMES,args.days,args.resume)
    stats,details={},[]
    for k in NAMES:
        info,rows=prepare(root,args.month,k,args.mode,args.offline)
        stats[k]=info
        details.extend(rows)
    link(details)
    for k in NAMES:
        save(out/(k+'_detail.csv'),(r for r in details if r['kind']==k),FIELDS)
    keys='kind keys summary different detail offset conflicts duplicates diagnosed'.split()
    save(out/'reconcile_overview.csv',[{f:s[f] for f in keys} for s in stats.values()],keys)
    if args.previous:
        previous_delta(args.previous,args.month,args.mode,details,out)
    from group_report import report
    path=report(out,args.month,args.mode,stats,details)
    (out/'batch.json').write_text(json.dumps(dict(month=args.month,mode=args.mode,version=VERSION,
        stats=stats,previous=str(args.previous or '')),indent=2,ensure_ascii=False))
    print(path)


if __name__=='__main__':
    execute()

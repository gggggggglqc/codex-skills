"""按核对类型保存同一只读事务的本地明细。完整提交后才允许复用。"""
import argparse
import csv
import gzip
import hashlib
import importlib
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

import pymysql
from pymysql.cursors import SSCursor, DictCursor
from fms_source_reconcile import source_queries, _date_ranges
from run_reconcile import SCRIPT_MAP
import purchase_in_stock_reconcile as purchase

NAMES = dict(purchase='采购入库', other_in='其他入库', other_out='其他出库',
             return_income='退货应收入库', no_order_return='无单退货入库', sales_outbound='销售出库')
VERSION = '1.1.0'


def connect():
    purchase.load_known_dotenvs(str(Path(__file__).parent))
    conn = pymysql.connect(host=purchase.env_required('DB_HOST'), user=purchase.env_required('DB_USER'),
                           password=purchase.env_required('DB_PASSWORD'), port=int(os.getenv('DB_PORT','3306')),
                           charset='utf8mb4', cursorclass=DictCursor, connect_timeout=12, read_timeout=600)
    with conn.cursor() as c:
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        c.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
    return conn


def period(month):
    dt = datetime.strptime(month, '%Y-%m')
    return str(dt), str((dt+timedelta(days=32)).replace(day=1)-timedelta(seconds=1))


def module(kind):
    return importlib.import_module(SCRIPT_MAP[kind][:-3])


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1048576), b''):
            h.update(chunk)
    return h.hexdigest()


def manifest(root, month, kind):
    folder = root/'snapshots'/kind
    data = json.loads((folder/'done.json').read_text())
    if (data['month'], data['version'], data['kind']) != (month, VERSION, kind):
        raise ValueError('快照账期、版本或类型不符')
    for side in ('common','factory','iom'):
        if digest(folder/(side+'.csv.gz')) != data[side]['sha256']:
            raise ValueError('快照校验失败 '+side)
    return data


def fetch(root, month, kind, days=1):
    start, end = period(month)
    m = module(kind)
    folder = root/'snapshots'/kind
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    marker = folder/'done.json'
    marker.unlink(missing_ok=True)
    info = dict(month=month, kind=kind, version=VERSION, started=str(datetime.now()))
    with connect() as conn:
        queries = source_queries(conn,m,kind)
        queries.append(('iom', m.iom_detail_sql(True)+' GROUP BY 1,2,3,4', [], False))
        for side, sql, params, date_only in queries:
            path = folder/(side+'.csv.gz')
            count = 0
            windows = list(_date_ranges(start,end,days)) if kind=='sales_outbound' else [(start,end)]
            with gzip.open(path,'wt',newline='',encoding='utf-8',compresslevel=1) as f:
                writer = csv.writer(f)
                for a,b in windows:
                    args = ([a[:10],b[:10]] if date_only else [a,b])+params
                    if side=='iom':
                        args = getattr(m,'ORDER_TYPES',[])+args+getattr(m,'ORDER_STATUSES',[])
                    with conn.cursor(SSCursor) as cur:
                        cur.execute(sql,args)
                        if len(cur.description) != (5 if side=='iom' else 9):
                            raise ValueError('来源列结构变化')
                        while True:
                            rows = cur.fetchmany(5000)
                            if not rows:
                                break
                            writer.writerows(rows)
                            count += len(rows)
                    print(kind,side,b,count,flush=True)
            info[side] = dict(rows=count,sha256=digest(path))
    info['ended']=str(datetime.now())
    temp = folder/'done.tmp'
    temp.write_text(json.dumps(info,indent=2))
    temp.replace(marker)


def collect(root, month, kinds, days=1, resume=False):
    failed = []
    for kind in kinds:
        if resume:
            try:
                manifest(root, month, kind)
                continue
            except (OSError,ValueError,KeyError):
                pass
        try:
            fetch(root,month,kind,days)
        except Exception as exc:
            print(kind, type(exc).__name__,str(exc)[:220],flush=True)
            failed.append(kind)
    if failed:
        raise RuntimeError('未完成：'+','.join(failed))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('month')
    p.add_argument('root',type=Path)
    p.add_argument('--resume',action='store_true')
    p.add_argument('--days',type=int,default=1)
    args=p.parse_args()
    collect(args.root,args.month,NAMES,args.days,args.resume)

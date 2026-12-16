import sys
import unittest
from decimal import Decimal as D
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from group_compare import compare, link


class GroupTest(unittest.TestCase):
    def check_rows(self, rows, mode='full', kind='other_in'):
        return compare(kind, sorted(rows), [], mode)

    def test_offset(self):
        rows=[('A','S','in','W',0,'6'),('A','S','in','W',1,'5'),
              ('B','S','in','W',0,'4'),('B','S','in','W',1,'5')]
        sums,diffs,count=self.check_rows(rows)
        self.assertEqual(count,2)
        self.assertEqual([d['diff'] for d in diffs],[D(1),D(-1)])
        self.assertEqual(sums[0]['diff'],0)
        self.assertEqual(self.check_rows(rows,'quick')[1],[])

    def test_warehouse(self):
        sums,ds,n=self.check_rows([('A','S','in','X',0,'5'),('A','S','in','Y',1,'5')])
        link(ds)
        self.assertEqual(len(ds),2)
        self.assertEqual({d['reason'] for d in ds},{'跨仓库候选'})

    def test_cross_kind(self):
        ds=self.check_rows([('A','S','in','X',0,'5')])[1]+self.check_rows(
            [('A','S','in','X',1,'5')],kind='purchase')[1]
        link(ds)
        self.assertEqual({d['reason'] for d in ds},{'跨类型候选'})

    def test_zero_null_direction(self):
        _,ds,n=self.check_rows([('A','S','in','X',1,'0'),('B','S','in','X',1,''),
            ('C','S','in','X',0,'3'),('C','S','out','X',1,'3')])
        self.assertEqual(n,4)
        self.assertEqual(ds[0]['reason'],'零数量单边')
        self.assertIsNone(ds[1]['diff'])
        self.assertEqual([r['diff'] for r in ds[2:]],[3,-3])

    def test_conflict_is_not_zero(self):
        issue=dict(order_code='A',goods_code='S',direction='in',decision='来源冲突',
                   failure_reason='单位不同',affected_pairs='[["W","S"]]')
        s,d,_=compare('other_in',[('A','S','in','W',1,'7')],[issue],'full')
        self.assertIsNone(s[0]['diff'])
        self.assertEqual((d[0]['fms'],d[0]['iom'],d[0]['diff']),(None,7,None))

    def test_nonunique_and_negative(self):
        _,ds,_=self.check_rows([('A','S','in','X',0,'-1'),('A','S','in','Y',1,'-1'),
                                ('A','S','in','Z',1,'-1')])
        link(ds)
        self.assertEqual([r['diff'] for r in ds],[-1,1,1])
        self.assertNotIn('跨仓库候选',{r['reason'] for r in ds})

    def test_bulk_equivalence(self):
        from fms_source_reconcile import FmsDataset
        results=[]
        for bulk in (False,True):
            ds=FmsDataset('other_in')
            self.addCleanup(ds.close)
            row=dict(goods_code='S',warehouse_code='W',total_num=1,direction='in')
            ds.add('common',[dict(row,order_code=c) for c in ('A','A','B','C','D')]+[
                dict(row,order_code='E',ownership='factory'),dict(row,order_code='F',total_num=None)])
            ds.add('factory',[dict(row,order_code='B'),dict(row,order_code='C',total_num=2)])
            ds.resolve(bulk=bulk)
            results.append((ds.summary(),ds.detail([('W','S')]),ds.blocking_issues()))
        self.assertEqual(results[0],results[1])
        self.assertEqual(len(results[0][2]),3)

    def test_snapshot_guard(self):
        import tempfile, json
        from group_snapshot import manifest, digest, VERSION
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            folder=root/'snapshots'/'purchase'
            folder.mkdir(parents=True)
            data=dict(month='2026-11',kind='purchase',version=VERSION)
            for side in ('common','factory','iom'):
                f=folder/(side+'.csv.gz')
                f.write_bytes(b'example')
                data[side]=dict(sha256=digest(f))
            (folder/'done.json').write_text(json.dumps(data))
            manifest(root,'2026-11','purchase')
            with self.assertRaises(ValueError):
                manifest(root,'2026-10','purchase')
            f.write_bytes(b'modified')
            with self.assertRaises(ValueError):
                manifest(root,'2026-11','purchase')

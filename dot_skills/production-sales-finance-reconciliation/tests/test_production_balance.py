import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from check_production_balance import compare


class ProductionBalance(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)
        self.main=dict(factory_code='F',warehouse_code='W',source_id='A',cost_detail_id='1',
                       material_code='A',product_type=1,status=20,reduce_status=10,total_cost=10,
                       labor_cost=1,workshop_cost=2,outside_cost=1,children=1,priced=1,picks=6)
        self.stock=[dict(order_type=57,district=1,warehouse_code='W',material_code='A',amount=10),
                    dict(order_type=166,district=1,material_code='M',amount=6)]

    def check(self,confirmed=True,rules=(9,10,11)):
        return {r[0].split()[0]:r for r in compare('2026-11',['F'],[1],[self.main],self.stock,
                [dict(material_code='M',amount=6)],rules,confirmed,self.path).rows}

    def test_equal_balances_can_hide_differences(self):
        self.assertEqual({r[1] for r in self.check().values()},{'一致'})
        for row in self.stock:
            row['amount']+=2
        rows=self.check()
        self.assertEqual([rows[k][5] for k in ('9','10','11A','11B')],[0,0,2,2])
        self.assertEqual(rows['11A'][1],'有差异')

    def test_single_sided_and_missing(self):
        self.stock.pop()
        rows=self.check()
        self.assertEqual(rows['10'][1],'待核')
        self.assertEqual(rows['11A'][1],'待核')
        self.assertEqual(rows['11B'][1],'一致')
        self.assertEqual(rows['9'][1],'一致')

    def test_scope_and_independence(self):
        self.assertEqual(self.check(False)['10'][1],'待核')
        self.main['picks']=None
        self.assertEqual(self.check(rules=[10])['10'][1],'一致')

    def test_offset(self):
        self.stock[-1]['amount']=5
        self.stock.append(dict(self.stock[-1],amount=1,material_code='X'))
        self.assertEqual(self.check()['11A'][1],'有差异')

    def test_missing_fee_does_not_block_comparing_materials(self):
        self.main['labor_cost']=None
        result=self.check()
        self.assertEqual(result['10'][1],'待核')
        self.assertEqual(result['11A'][1],'一致')
        self.assertEqual(result['11B'][1],'一致')

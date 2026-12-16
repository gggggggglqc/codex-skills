"""Offline examples for the production cost checks."""
import sys
import unittest
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from check_cost_rules import balance, pricing


class CostRules(unittest.TestCase):
    def setUp(self):
        base = dict(material_code='W',factory_code='A',wh='X',row_id=1,doc='T',qty=D(2),price=D(0))
        self.data = dict(wh=[dict(wh='X',district=3,org=2)], prices=[],
                         finance=[dict(base,src=99)], business=[dict(base,src=99)],
                         picks=[dict(base,amount=D(0),status=20,reduce_status=10)],
                         imc=[dict(base,src=99,amount=D(0),district=3,org=2)])
        self.config = {('A','W'):True}

    def check(self):
        return pricing(self.data,'2027-01',self.config,99)

    def test_only_previous_month_zero_and_missing(self):
        self.data['prices']=[dict(material_code='W',district=3,org=2,m='2026-11',cost_price=D(5))]
        self.assertEqual({r['status'] for r in self.check()},{'MATCH'})
        self.data['prices'][0]['m']='2026-12'
        self.assertEqual({r['diff'] for r in self.check()},{D(-5)})
        self.data['prices'][0]['cost_price']=None
        self.assertEqual({r['status'] for r in self.check()},{'MATCH'})
        self.config.clear()
        self.assertEqual({r['status'] for r in self.check()},{'REVIEW'})

    def test_mixed_factories_and_source(self):
        self.data['prices']=[dict(material_code='W',district=3,org=2,m='2027-01',delivery_cost_price=D(8))]
        self.config['B','W']=False
        for k in ('finance','business','imc','picks'):
            self.data[k].append(dict(self.data[k][0],factory_code='B',row_id=2,price=D(8),amount=D(16),src=4))
        self.assertEqual({r['status'] for r in self.check()},{'MATCH'})
        self.data['finance'][0]['src']=4
        self.assertEqual(self.check()[0]['status'],'DIFF')
        self.data['picks'].clear()
        self.assertIn('REVIEW',{r['status'] for r in self.check()})

    def test_balance_root_and_direct_only(self):
        main = dict(factory_code='A',source_id='s',cost_detail_id='1',product_type=1,
                    status=20,reduce_status=10,children=1,priced=1,total_cost=D(9),
                    picks=D(8),labor_cost=D(2),workshop_cost=D(1),outside_cost=D(0))
        co = dict(main,cost_detail_id='2',product_type=2,total_cost=D(2),children=0,priced=0,picks=None)
        self.assertEqual(balance([main,co])[0]['status'],'MATCH')
        self.assertEqual(balance([main])[0]['diff'],D(-2))
        self.assertEqual(balance([co])[0]['status'],'REVIEW')
        self.assertEqual(balance([main,main])[0]['status'],'REVIEW')
        self.assertEqual(balance([dict(main,priced=0)])[0]['status'],'REVIEW')
        self.assertEqual(balance([]),[])

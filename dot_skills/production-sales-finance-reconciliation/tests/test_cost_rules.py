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

    def test_chinese_export_headers(self):
        import csv
        from tempfile import TemporaryDirectory
        from check_cost_rules import export_csv, HEADERS
        with TemporaryDirectory() as folder:
            for name, rows, label in (
                ('rule8', self.check(), '实际单价（元）'),
                ('rule9', [{'factory':'A', 'left':D('1.001'), 'status':'DIFF'}], '产出合计'),
                ('rule9_roots', [{'status':20, 'source':'roots'}], '成本计算状态'),
            ):
                path = Path(folder)/(name+'.csv')
                for records in (rows, []):
                    export_csv(path, records)
                    with path.open(encoding='utf-8-sig', newline='') as f:
                        header, *body = csv.reader(f)
                    self.assertIn(label, header)
                    self.assertNotRegex(''.join(header), '[A-Za-z_]')
                    self.assertEqual(len(set(header)), len(HEADERS[name]))
                    self.assertEqual(body, [['' if row.get(k) is None else str(row[k])
                                             for k in HEADERS[name]] for row in records])


class Rule9Workbook(unittest.TestCase):
    def test_export(self):
        from tempfile import TemporaryDirectory
        from openpyxl import load_workbook
        from check_cost_rules import export_csv, export_rule9_excel

        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            export_csv(out/'rule9.csv', [dict(factory='A', status='DIFF', diff=D('-0.000002'),
                                               diff_2dp=D('0.00'))])
            export_csv(out/'rule9_roots.csv', [dict(factory_code='A', source_id='1234567890123456789')])
            stamped = export_rule9_excel(out, '2026-01', ['A','B'], stamp='20300405')
            self.assertEqual(stamped.name, '2026年1月_产销核算_规则9实际还原平衡核对_20300405.xlsx')
            book = load_workbook(export_rule9_excel(out, '2026-01', ['A','B']))
            self.assertEqual(book.sheetnames, ['说明', '规则9汇总', '规则9根行明细'])
            self.assertIn('缺少根行的工厂：B', book['说明']['A4'].value)
            self.assertEqual(book.worksheets[1]['J2'].value, -0.000002)
            self.assertIn('尾差', book.worksheets[1]['M2'].value)
            self.assertEqual(book.worksheets[2]['C2'].value, '1234567890123456789')
            self.assertIsNone(book.worksheets[2]['I2'].value)
            book.close()
            draft = out/'规则9钉钉回复.txt'
            self.assertIn('有待核项', draft.read_text(encoding='utf-8'))
            for rows, expected in [
                ([], '无可比记录'),
                ([dict(factory='A', status='MATCH')], '已核范围内一致'),
                ([dict(factory='A', status='DIFF', diff=D('0.000002'), diff_2dp=D('0'))], '仅有尾差'),
                ([dict(factory='A', status='DIFF', diff_2dp=D('-12.34')),
                  dict(factory='B', status='DIFF', diff_2dp=D('12.34'))], '产出比投入多 12.34 元'),
            ]:
                export_csv(out/'rule9.csv', rows)
                export_rule9_excel(out, '2026-01')
                body = draft.read_text(encoding='utf-8')
                self.assertIn(expected, body)
                self.assertTrue(3 <= len(body.splitlines()) <= 8)
                self.assertEqual(body.splitlines()[-1], '—— 小钉自动核对')

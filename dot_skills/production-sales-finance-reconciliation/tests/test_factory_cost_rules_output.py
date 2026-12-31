"""Offline rendering checks for factory rules 1-7, rule 8/9, rule 10 and rule 11."""
import csv
import json
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import cost_rules_output
import factory_rules_output
import production_balance_output
from check_cost_rules import export_csv as export_cost_csv
from check_factory_rules import write_csv
from reporting import VERSION


RULE_ROWS_HEADER = ['factory_code', 'warehouse_code', 'order_id', 'link_id', 'material_code',
                    'base_unit_code', 'left_rows', 'right_rows', 'left_value', 'right_value',
                    'diff', 'diff_2dp', 'status', 'issues']
DETAIL_HEADER = ['source', 'row_id', 'order_id', 'link_id', 'source_detail_id', 'business_time',
                 'factory_code', 'warehouse_code', 'material_code', 'base_unit_code',
                 'product_type', 'calc_status', 'valid_status', 'metric', 'issue']


def _write_csv(path, headers, rows):
    with Path(path).open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows(rows)


def _factory_fixture(directory, rules):
    names = ('iom_finish', 'finance_finish', 'cost_root', 'produce_cost',
             'iom_take', 'mes_take', 'finance_outsourcing', 'mes_report')
    summary = {
        'version': '0', 'month': '2030-02', 'start': '2030-02-01', 'end_exclusive': '2030-03-01',
        'factory_codes': ['F1'], 'warehouse_codes': None, 'material_codes': None,
        'queried_at': '2030-03-04T10:00:00+08:00', 'rules': [],
    }
    for rule in rules:
        matched = {
            'factory_code': 'F1', 'warehouse_code': 'W1', 'order_id': 'O1', 'link_id': 'L1',
            'material_code': 'M1', 'base_unit_code': 'PCS', 'left_rows': 1, 'right_rows': 1,
            'left_value': '10', 'right_value': '10', 'diff': '0', 'diff_2dp': '0',
            'status': 'MATCH', 'issues': '',
        }
        changed = dict(matched, material_code='M2', left_value='8', right_value='10',
                       diff='-2', diff_2dp='-2', status='DIFF', issues='')
        rows = [matched, changed]
        if rule == 7:
            rows = [matched, changed]
        _write_csv(directory / f'rule{rule}.csv', RULE_ROWS_HEADER,
                   [[row[key] for key in RULE_ROWS_HEADER] for row in rows])
        for side in ('left', 'right'):
            _write_csv(directory / f'rule{rule}_{side}.csv', DETAIL_HEADER, [])
        counts = {'MATCH': 1, 'DIFF': 1, 'REVIEW': 0, 'LEFT_ONLY': 0, 'RIGHT_ONLY': 0}
        summary['rules'].append({
            'rule': rule, 'state': 'NEEDS_REVIEW', 'left_rows': 1, 'right_rows': 1,
            'counts': counts, 'left_sources': [names[(rule - 1) % len(names)]],
            'right_sources': [names[rule % len(names)]],
        })
    (directory / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False), encoding='utf-8')
    return summary


class FactoryRulesOutput(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def test_full_workbook_report_and_reply(self):
        _factory_fixture(self.out, range(1, 8))
        result = factory_rules_output.render(self.out / 'summary.json', stamp='20300305')
        self.assertEqual(result['stamp'], '20300305')
        self.assertEqual(result['month'], '2030-02')
        expected = ['核对总览', '规则1差异明细', '规则2差异明细', '规则3差异明细',
                    '规则4差异明细', '规则5差异明细', '规则6差异明细', '规则7说明', '口径说明']
        self.assertEqual(result['sheets'], expected)
        self.assertEqual(Path(result['xlsx']).name, '2030年2月_产销核算_1-7项核对_20300305.xlsx')
        book = load_workbook(result['xlsx'], read_only=True)
        try:
            self.assertEqual(book.sheetnames, expected)
            self.assertEqual(book['规则7说明']['A1'].value, '项目')
            self.assertEqual(book['规则2差异明细']['A2'].value, 'F1')
        finally:
            book.close()
        narrative = (self.out / '核对报告.md').read_text(encoding='utf-8')
        self.assertIn('2030-02 工厂财务核对 核对报告', narrative)
        self.assertIn(f'**技能版本：{VERSION}**', narrative)
        self.assertIn('2 完工量与实际还原', narrative)
        reply = (self.out / '钉钉回复.txt').read_text(encoding='utf-8')
        lines = reply.strip().splitlines()
        self.assertTrue(3 <= len(lines) <= 8)
        self.assertIn('技能版本：' + VERSION, reply)
        self.assertEqual(lines[-1], '—— 小钉自动核对')

    def test_trimmed_rules_and_queried_at_priority(self):
        _factory_fixture(self.out, (2, 7))
        result = factory_rules_output.render(self.out, stamp=None)
        self.assertEqual(result['stamp'], '20300304')
        self.assertEqual(result['sheets'], ['核对总览', '规则2差异明细', '规则7说明', '口径说明'])
        self.assertEqual(Path(result['xlsx']).name, '2030年2月_产销核算_1-7项核对_20300304.xlsx')

    def test_report_matches_check_summaries_rows(self):
        from check_summaries import factory_report
        summary = _factory_fixture(self.out, (1, 4))
        reference = self.out / 'reference'
        reference.mkdir()
        _factory_fixture(reference, (1, 4))
        report = factory_rules_output.build_report(summary, self.out)
        factory_report(summary, reference)
        self.assertEqual(len(report.rows), 2)
        self.assertEqual([row[0] for row in report.rows], ['1 报工关联', '4 完工金额与实际还原'])
        self.assertIn('最大单组差', report.rows[1][6])


class CostRulesOutput(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def test_rule8_workbook_report_and_reply(self):
        base = dict(side='finance', factory='F1', warehouse='W1', material='M1', district='D1', org='2',
                    doc='DOC1', row_id='R1', source='4', expected_source='4', qty=Decimal('2'),
                    amount=Decimal('4'), left=Decimal('2'), right=Decimal('2'), diff=Decimal('0'),
                    diff_2dp=Decimal('0'), status='MATCH', issues='')
        records = [
            base,
            dict(base, row_id='R2', material='M2', left=None, right=None, diff=None, diff_2dp=None,
                 status='REVIEW', issues='单价缺失'),
            dict(base, side='business', row_id='R3', material='M3', left=Decimal('3'),
                 right=Decimal('2'), diff=Decimal('1'), diff_2dp=Decimal('1'), status='DIFF',
                 issues='来源不符'),
            dict(base, side='picks', row_id='R4', material='M4', qty=Decimal('3'),
                 amount=Decimal('6'), left=Decimal('2'), right=Decimal('2')),
            dict(base, side='imc', row_id='R5', factory=None, warehouse=None, material='M5',
                 qty=Decimal('1'), amount=Decimal('2'), status='REVIEW', issues='无对应财务领料或来源不匹配'),
            dict(base, side='关联单据', row_id=None, issues='X仅有finance', left=None, right=None,
                 diff=None, diff_2dp=None, status='REVIEW'),
            dict(base, side='区域', row_id=None, issues='Y仅有imc', left=None, right=None,
                 diff=None, diff_2dp=None, status='REVIEW'),
        ]
        export_cost_csv(self.out / 'rule8.csv', records)
        (self.out / 'summary.json').write_text(json.dumps({
            'month': '2030-02', 'version': '0', 'rules': [{'rule': 8, 'state': '待核'}]},
            ensure_ascii=False), encoding='utf-8')
        result = cost_rules_output.render(self.out, stamp='20300215')
        self.assertEqual(result['sheets'],
                         ['核对总览', '取数覆盖', '待核原因汇总', '单侧提示汇总', '差异明细'])
        self.assertEqual(Path(result['xlsx']).name,
                         '2030年2月_产销核算_水口料及领料取价一致性核对_20300215.xlsx')
        book = load_workbook(result['xlsx'], read_only=True)
        try:
            self.assertEqual(book.sheetnames, result['sheets'])
            rows = list(book['差异明细'].iter_rows(values_only=True))
            self.assertEqual(rows[1][0], 'business')
        finally:
            book.close()
        narrative = (self.out / '核对报告.md').read_text(encoding='utf-8')
        self.assertIn('2030-02 水口料及领料取价一致性核对 核对报告', narrative)
        self.assertIn(f'**技能版本：{VERSION}**', narrative)
        self.assertIn('8 领料取价 · 财务领料', narrative)
        reply = (self.out / '钉钉回复.txt').read_text(encoding='utf-8')
        lines = reply.strip().splitlines()
        self.assertTrue(3 <= len(lines) <= 8)
        self.assertIn('技能版本：' + VERSION, reply)
        self.assertEqual(lines[-1], '—— 小钉自动核对')

    def test_rule9_report_only_uses_existing_outputs(self):
        export_cost_csv(self.out / 'rule9.csv', [
            dict(factory='F1', main=Decimal('10'), coproduct=Decimal('2'), picks=Decimal('6'),
                 labor=Decimal('1'), workshop=Decimal('2'), outside=Decimal('3'),
                 left=Decimal('12'), right=Decimal('12'), diff=Decimal('0'),
                 diff_2dp=Decimal('0'), status='MATCH', issues=''),
            dict(factory='F2', main=Decimal('5'), coproduct=Decimal('0'), picks=Decimal('3'),
                 labor=Decimal('1'), workshop=Decimal('1'), outside=Decimal('0'),
                 left=Decimal('5'), right=Decimal('5'), diff=Decimal('0.000001'),
                 diff_2dp=Decimal('0'), status='DIFF', issues=''),
        ])
        export_cost_csv(self.out / 'rule9_roots.csv', [])
        path = cost_rules_output.render_rule9_report(self.out, '2030-02')
        narrative = Path(path).read_text(encoding='utf-8')
        self.assertIn('2030-02 规则9 实际成本还原投入产出平衡核对', narrative)
        self.assertIn(f'**技能版本：{VERSION}**', narrative)
        self.assertIn('9 实际还原 F1', narrative)
        self.assertIn('原值有尾差，按分为零', narrative)
        reply = (self.out / '钉钉回复.txt').read_text(encoding='utf-8')
        lines = reply.strip().splitlines()
        self.assertTrue(3 <= len(lines) <= 8)
        self.assertIn('2030年2月 规则9实际成本还原核对', reply)
        self.assertIn('技能版本：' + VERSION, reply)
        self.assertEqual(lines[-1], '—— 小钉自动核对')
        self.assertFalse((self.out / '规则9钉钉回复.txt').exists())

    def test_combined_rule8_rule9_deliverables(self):
        from check_cost_rules import deliver
        base = dict(side='finance', factory='F1', warehouse='W1', material='M1', district='D1', org='2',
                    doc='DOC1', row_id='R1', source='4', expected_source='4', qty=Decimal('2'),
                    amount=Decimal('4'), left=Decimal('2'), right=Decimal('2'), diff=Decimal('0'),
                    diff_2dp=Decimal('0'), status='MATCH', issues='')
        export_cost_csv(self.out / 'rule8.csv', [base])
        export_cost_csv(self.out / 'rule9.csv', [
            dict(factory='F1', main=Decimal('10'), coproduct=Decimal('2'), picks=Decimal('6'),
                 labor=Decimal('1'), workshop=Decimal('2'), outside=Decimal('3'),
                 left=Decimal('12'), right=Decimal('12'), diff=Decimal('0'),
                 diff_2dp=Decimal('0'), status='MATCH', issues='')])
        export_cost_csv(self.out / 'rule9_roots.csv', [dict(factory_code='F1', source_id='123')])
        summary = {'month': '2030-02', 'version': VERSION,
                   'queried_at': '2030-03-04T10:00:00+08:00',
                   'rules': [{'rule': 8, 'state': '一致'}, {'rule': 9, 'state': '一致'}]}
        (self.out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False), encoding='utf-8')
        result = deliver(self.out, '2030-02', summary)
        self.assertEqual(result['stamp'], '20300304')
        self.assertTrue((self.out / '2030年2月_产销核算_水口料及领料取价一致性核对_20300304.xlsx').exists())
        self.assertTrue((self.out / '2030年2月_产销核算_规则9实际还原平衡核对_20300304.xlsx').exists())
        narrative = (self.out / '核对报告.md').read_text(encoding='utf-8')
        self.assertIn('2030年2月 生产成本专项核对 核对报告', narrative)
        self.assertIn('8 领料取价 · 财务领料', narrative)
        self.assertIn('9 实际还原 F1', narrative)
        self.assertIn('rule8.csv、rule9.csv', narrative)
        reply = (self.out / '钉钉回复.txt').read_text(encoding='utf-8')
        self.assertTrue(3 <= len(reply.strip().splitlines()) <= 8)
        self.assertIn('2030年2月 生产成本专项核对', reply)
        self.assertEqual(Path(result['rule9']).name,
                         '2030年2月_产销核算_规则9实际还原平衡核对_20300304.xlsx')


class ProductionBalanceOutput(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def test_rule10_six_sheets_report_and_reply(self):
        run = self.out / 'rule10_run'
        run.mkdir()
        fields = ['月份', '人工费', '制造费用', '委外加工费', '存货领料成本', '投入合计',
                  '存货完工入库金额', '产出减投入', '差额（元，保留两位）', '结论', '说明']
        write_csv(run / '规则10存货平衡.csv', [{
            '月份': '2030-02', '人工费': Decimal('1'), '制造费用': Decimal('2'),
            '委外加工费': Decimal('3'), '存货领料成本': Decimal('4'), '投入合计': Decimal('10'),
            '存货完工入库金额': Decimal('10.5'), '产出减投入': Decimal('0.5'),
            '差额（元，保留两位）': Decimal('0.50'), '结论': '有差异', '说明': '完工减领料和本级费用',
        }], fields)
        result = production_balance_output.render_rule10(run, stamp='20300220')
        expected = ['核对总览', '规则10存货平衡', '分厂汇总', '分仓及区域明细', '完工差异物料', '核对范围与口径']
        self.assertEqual(result['sheets'], expected)
        self.assertEqual(Path(result['xlsx']).name,
                         '2030年2月_产销核算_存货成本平衡核对_20300220.xlsx')
        book = load_workbook(result['xlsx'], read_only=True)
        try:
            self.assertEqual(book.sheetnames, expected)
        finally:
            book.close()
        narrative = (run / '核对报告.md').read_text(encoding='utf-8')
        self.assertIn('2030-02 存货成本平衡核对 核对报告', narrative)
        self.assertIn('10 存货投入产出', narrative)
        reply = (run / '钉钉回复.txt').read_text(encoding='utf-8')
        lines = reply.strip().splitlines()
        self.assertTrue(3 <= len(lines) <= 8)
        self.assertIn('技能版本：' + VERSION, reply)
        self.assertEqual(lines[-1], '—— 小钉自动核对')

    def test_rule11_seven_sheets_report_and_reply(self):
        run = self.out / 'rule11_run'
        run.mkdir()
        _write_csv(run / '规则11A领料对比.csv',
                   ['物料编码', '存货金额', '还原金额', '存货减还原', '按分差额', '结论', '说明'],
                   [['M1', '10.000000', '10.000000', '0.000000', '0.00', '一致', ''],
                    ['M2', '5.000000', '5.000001', '-0.000001', '0.00', '有差异', '']])
        _write_csv(run / '规则11B完工对比.csv',
                   ['完工仓编码', '物料编码', '存货金额', '还原金额', '存货减还原', '按分差额', '结论', '说明'],
                   [['W1', 'M1', '10.010000', '10.000000', '0.010000', '0.01', '有差异', '']])
        (run / '核对摘要.md').write_text('# 2030-02 生产成本核对\n', encoding='utf-8')
        result = production_balance_output.render_rule11(run, stamp='20300228')
        expected = ['核对总览', '规则11A领料对比', '规则11B完工对比', '11B分仓汇总',
                    '11B差异TOP20', '11A尾差明细', '取数证据']
        self.assertEqual(result['sheets'], expected)
        self.assertEqual(Path(result['xlsx']).name,
                         '2030年2月_产销核算_两侧成本一致性核对_20300228.xlsx')
        book = load_workbook(result['xlsx'], read_only=True)
        try:
            self.assertEqual(book.sheetnames, expected)
            self.assertEqual(book['11B差异TOP20']['A2'].value, 'W1')
        finally:
            book.close()
        narrative = (run / '核对报告.md').read_text(encoding='utf-8')
        self.assertIn('2030-02 两侧成本一致性核对 核对报告', narrative)
        self.assertIn('11A 领料成本', narrative)
        self.assertIn('11B 完工成本', narrative)
        reply = (run / '钉钉回复.txt').read_text(encoding='utf-8')
        lines = reply.strip().splitlines()
        self.assertTrue(3 <= len(lines) <= 8)
        self.assertIn('技能版本：' + VERSION, reply)
        self.assertEqual(lines[-1], '—— 小钉自动核对')

    def test_compare_renders_only_executed_rule(self):
        from check_production_balance import compare
        root = dict(factory_code='F', warehouse_code='W', source_id='A', cost_detail_id='1',
                    material_code='M', product_type=1, status=20, reduce_status=10,
                    total_cost=Decimal('10'), labor_cost=Decimal('1'), workshop_cost=Decimal('2'),
                    outside_cost=Decimal('1'), children=1, priced=1, picks=Decimal('6'))
        stock = [dict(order_type=57, district=1, warehouse_code='W', material_code='M', amount=Decimal('10')),
                 dict(order_type=166, district=1, material_code='M', amount=Decimal('6'))]
        picks = [dict(material_code='M', amount=Decimal('6'))]
        ten = self.out / 'ten'
        eleven = self.out / 'eleven'
        ten.mkdir()
        eleven.mkdir()
        compare('2030-02', ['F'], [1], [root], stock, picks, [10], True, ten, stamp='20300201')
        self.assertTrue(any('存货成本平衡核对' in path.name for path in ten.iterdir()))
        self.assertFalse(any('两侧成本一致性核对' in path.name for path in ten.iterdir()))
        compare('2030-02', ['F'], [1], [root], stock, picks, [11], True, eleven, stamp='20300201')
        self.assertTrue(any('两侧成本一致性核对' in path.name for path in eleven.iterdir()))
        self.assertFalse(any('存货成本平衡核对' in path.name for path in eleven.iterdir()))


if __name__ == '__main__':
    unittest.main()

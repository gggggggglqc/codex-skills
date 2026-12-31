"""Offline checks for deterministic fixed-asset and amortization deliverables."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import amortization_output
import fixed_asset_output
from reporting import VERSION

ASSET_SHEETS = ['核对总览', '原值_科目', '原值_所属', '累计折旧_科目', '累计折旧_所属',
                '当月折旧计提', '凭证明细', '差异明细', '校验与口径']
AMORT_SHEETS = ['核对总览', '摊销明细', '科目汇总', '卡片依据', '专利及土地',
                '余额计算', '凭证依据', '凭证核对', '摊销进度']


def asset_core():
    return {
        'original': {
            'balance_summary': [{
                'subject_code': '1601.01', 'business_start': '100', 'finance_start': '100',
                'opening_difference': '0', 'business_end': '120', 'finance_end': '120',
                'ending_difference': '0', 'business_movement': '20', 'finance_movement': '20',
                'movement_difference': '0', 'end_status': '核平'}],
            'owners': [{
                'subject_code': '1601.01', 'owner_code': '001', 'owner_name': '所属一',
                'business_start': '100', 'finance_start': '100', 'opening_difference': '0',
                'business_amount': '120', 'finance_amount': '120', 'difference': '0',
                'business_movement': '20', 'finance_movement': '20', 'movement_difference': '0',
                'status': '核平'}],
            'issues': [], 'limitations': ['历史重建限制'],
            'ledger': [{'account_book_code': '065'}],
        },
        'cumulative': {
            'owners': [{
                'subject_code': '1602.01', 'owner_code': '001', 'owner_name': '所属一',
                'business_start': '50', 'finance_start': '50', 'opening_difference': '0',
                'business_amount': '55', 'finance_amount': '55', 'difference': '0',
                'business_movement': '5', 'finance_movement': '5', 'movement_difference': '0',
                'status': '金额一致'}],
            'summary': [{
                'subject_code': '1602.01', 'business_start': '50', 'finance_start': '50',
                'opening_difference': '0', 'business_amount': '55', 'finance_amount': '55',
                'difference': '0', 'business_movement': '5', 'finance_movement': '5',
                'movement_difference': '0', 'owner_groups': 1, 'ending_difference_groups': 0,
                'period_difference_groups': 0}],
            'totals': {},
        },
        'depreciation': [{'recognized_amount': '5'}],
        'vouchers': [{
            'voucher_id': 'v1', 'voucher_no': 1, 'business_date': '2026-11-02',
            'fiscal_period': '2026.08', 'voucher_status': 1, 'voucher_resource': 22,
            'strategy_name': '策略', 'subject_code': '1601.01', 'accounting_dimension': '2_&_001',
            'resume': '摘要', 'debit_standard_currency_amount': '20',
            'credit_standard_currency_amount': '0', 'voucher_detail_id': 'd1'}],
    }


def legacy_asset_analysis():
    data = asset_core()
    data.update({
        'queried_at': '2026-12-03T13:48:24', 'month': '2026-11', 'fiscal_period': '2026.08',
        'account_set': 5, 'org_code': '065', 'currency': 'CNY',
        'depreciation_compare': [{
            'subject_code': '1602.01', 'owner_code': '001', 'owner_name': '所属一',
            'business_amount': '5', 'finance_amount': '5', 'difference': '0', 'status': '金额一致'}],
        'controls': [{
            'kind': '原值', 'subject_code': '1601.01', 'voucher_debit': '20',
            'ledger_debit': '20', 'debit_difference': '0', 'voucher_credit': '0',
            'ledger_credit': '0', 'credit_difference': '0', 'next_opening_difference': None,
            'rollforward_difference': '0'}],
        'voucher_classes': [{'voucher_detail_id': 'd1', 'business_class': '资产建档带入'}],
        'historical_master_capture': '2026-10-14T00:00:00',
    })
    return data


def current_asset_analysis():
    data = asset_core()
    data['vouchers'][0]['business_class'] = '资产建档带入'
    data.update({
        'scope': {'month': '2026-11', 'fiscal_period': '2026.08', 'account_set': 5,
                  'org_code': '065', 'account_book_code': '065', 'currency': 'CNY'},
        'period': {'fiscal_period': '2026.08', 'close_account_status': 0, 'close_time': None},
        'queried_at': '2026-12-03T13:48:24',
        'finance_basis': '未结账暂核：期初＋全状态凭证推算',
        'depreciation_compare': [{
            'subject_code': '1602.01', 'owner_code': '001', 'business_amount': '5',
            'finance_amount': '5', 'difference': '0', 'status': '金额一致'}],
        'controls': [{
            'subject_code': '1601.01', 'accounting_dimension': '2_&_001',
            'voucher_debit': '20', 'voucher_credit': '0', 'finance_debit': '20',
            'finance_credit': '0', 'debit_difference': '0', 'credit_difference': '0',
            'next_opening_difference': None, 'finance_rollforward_difference': '0'}],
        'voucher_status_counts': {'1': 1},
        'issues': [], 'historical_master_capture': None,
    })
    return data


def amortization_fixture(dimension):
    analysis = {
        'scope': {'account_set': 5, 'org_code': '065', 'account_book_code': '065',
                  'currency': 'CNY', 'month': '2026-12', 'fiscal_period': '2026.09',
                  'extra_subjects': []},
        'period': {'fiscal_period': '2026.09', 'business_date_start': '2026-12-01',
                   'business_date_end': '2026-12-31', 'close_account_status': 0,
                   'close_time': '1970-01-01 08:00:01'},
        'queried_at': '2026-12-31T17:19:12',
        'finance_basis': '未结账暂核：期初＋全状态凭证推算',
        'ordinary': [{
            'key': ['1801.01', '2_&_477'], 'subject_name': '长期待摊费用',
            'dimension_name': '所属部门', 'cards': ['C1'], 'business': '100',
            'opening': '0', 'finance': '100', 'finance_debit': '100', 'finance_credit': '0',
            'posted_finance': '0', 'voucher_debit': '100', 'voucher_credit': '0',
            'posted_debit': '0', 'posted_credit': '0', 'source_count': 1,
            'voucher_count': 1, 'difference': '0', 'status': '一致',
            'prior_difference': None, 'posted_difference': '0'}],
        'special': [{
            'mode': 'patent', 'cards': ['PC1'], 'gross_key': ['1701.01.01', '2_&_55'],
            'accumulated_key': ['1702.01.01', '2_&_55'], 'conflict': False,
            'gross_finance': '10', 'amortized_finance': '2', 'gross_card': '10',
            'amortized_card': '2', 'gross_difference': '0', 'amortized_difference': '0',
            'status': '一致'},
            {'mode': 'net_balance', 'cards': ['LC1'], 'gross_key': ['1701.04', '2_&_477'],
             'accumulated_key': ['1702.04', '2_&_477'], 'conflict': False,
             'gross_finance': '50', 'amortized_finance': '10', 'finance_net': '40',
             'card_balance': '40', 'difference': '0', 'status': '一致'}],
        'unmatched_special_finance': [], 'issues': [],
        'cards': [{'amortize_card_code': 'C1', 'amortize_card_name': '卡片一',
                   'card_status': 2, 'category': '纳入', 'included': True,
                   'subject_code': '1801.01', 'accounting_dimension': '2_&_477',
                   'gross': '100', 'successful': '0', 'remaining': '100',
                   'no_amortize_amount': '100', 'share_rule_id': 'R1',
                   'rule_name': '策略', 'first_period': '2026.09'}],
        'voucher_checks': [{
            'card': 'C1', 'expected': '100', 'voucher_amount': '100', 'difference': '0',
            'status': '一致', 'voucher_ids': ['v1'], 'voucher_detail_ids': ['d1'],
            'voucher_dimensions': ['2_&_477']}],
        'voucher_status_counts': {'1': 1, '2': 1},
        'finance_rows': [{
            'key': ['1801.01', '2_&_477'], 'opening': '0', 'finance': '100',
            'finance_debit': '100', 'finance_credit': '0', 'posted_finance': '0',
            'voucher_debit': '100', 'voucher_credit': '0', 'posted_debit': '0',
            'posted_credit': '0', 'source_count': 1, 'voucher_count': 1}],
        'vouchers': [
            {'voucher_id': 'v1', 'business_date': '2026-12-01', 'voucher_status': 1,
             'voucher_no': 1, 'resource_no': '', 'voucher_detail_id': 'd1',
             'subject_code': '1801.01', 'accounting_dimension': '2_&_477',
             'currency_code': 'CNY', 'debit': '100', 'credit': '0', 'resume': '摘要一'},
            {'voucher_id': 'v2', 'business_date': '2026-12-02', 'voucher_status': 2,
             'voucher_no': 2, 'resource_no': '', 'voucher_detail_id': 'd2',
             'subject_code': '1801.01', 'accounting_dimension': '2_&_',
             'currency_code': 'CNY', 'debit': '5', 'credit': '0', 'resume': '占位维度'}],
        'special_configuration': {},
    }
    source = {
        'queried_at': '2026-12-31T17:19:12', 'period': analysis['period'],
        'scope': analysis['scope'], 'special': {}, 'results': {
            'cards': analysis['cards'],
            'details': [
                {'amortize_card_code': 'C1', 'fiscal_period': '2026.09',
                 'amortize_amount': '100', 'amortize_status': 1, 'voucher_id': 'v1'},
                {'amortize_card_code': 'C1', 'fiscal_period': '2026.09',
                 'amortize_amount': '30', 'amortize_status': 0}],
            'rules': [{'share_rule_id': 'R1', 'share_rule_name': '策略'}],
            'configs': [{'share_rule_id': 'R1', 'wait_share_subject_code': '1801.01',
                         'wait_share_accounting_dimension_source': 1,
                         'wait_share_accounting_dimension': dimension}],
            'balances': [], 'vouchers': [], 'subjects': [],
            'departments': [{'id': 477, 'department': '所属部门'}], 'auxiliary': []}}
    return analysis, source


class AssetAmortOutputTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def _asset(self, data, stamp=None):
        path = self.out / 'analysis.json'
        path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        return fixed_asset_output.render(path, out_dir=self.out / 'out', stamp=stamp)

    def _amort(self, dimension):
        analysis, source = amortization_fixture(dimension)
        analysis_path = self.out / 'amortization-analysis.json'
        source_path = self.out / 'amortization-source.json'
        analysis_path.write_text(json.dumps(analysis, ensure_ascii=False), encoding='utf-8')
        source_path.write_text(json.dumps(source, ensure_ascii=False), encoding='utf-8')
        return amortization_output.render(analysis_path, source_path, out_dir=self.out / 'out')

    def _assert_deliverables(self, result, sheets, month_subject):
        self.assertEqual(result['sheets'], sheets)
        workbook = load_workbook(result['workbook'])
        self.assertEqual(workbook.sheetnames, sheets)
        self.assertIn(VERSION, workbook['核对总览']['A2'].value)
        report = Path(result['narrative']).read_text(encoding='utf-8')
        self.assertIn(f'技能版本：{VERSION}', report)
        self.assertIn('| 核对项 | 结论 |', report)
        self.assertIn(month_subject, Path(result['workbook']).name)
        reply = Path(result['reply']).read_text(encoding='utf-8').strip().splitlines()
        self.assertTrue(3 <= len(reply) <= 8)
        self.assertEqual(reply[-1], '—— 小钉自动核对')
        self.assertTrue(any(line.startswith('技能版本：') for line in reply))
        return workbook

    def test_legacy_asset_schema(self):
        result = self._asset(legacy_asset_analysis())
        self.assertEqual(result['stamp'], '20261203')
        self.assertEqual(Path(result['workbook']).name, '2026年11月_产销核算_固资核对_20261203.xlsx')
        self._assert_deliverables(result, ASSET_SHEETS, '产销核算_固资核对')

    def test_current_asset_schema_and_stamp(self):
        result = self._asset(current_asset_analysis(), stamp='20261209')
        self.assertEqual(result['stamp'], '20261209')
        self.assertEqual(Path(result['workbook']).name, '2026年11月_产销核算_固资核对_20261209.xlsx')
        workbook = self._assert_deliverables(result, ASSET_SHEETS, '产销核算_固资核对')
        sheet = workbook['当月折旧计提']
        self.assertEqual(sheet['C2'].value, '所属一')
        controls = workbook['校验与口径']
        self.assertIn('核算维度', [controls.cell(2, col).value for col in range(1, 12)])

    def test_amortization_raw_and_normalized_source(self):
        raw = self._amort('2_&_')
        workbook = self._assert_deliverables(raw, AMORT_SHEETS, '产销核算_摊销核对')
        self.assertEqual(Path(raw['workbook']).name, '2026年12月_产销核算_摊销核对_20261231.xlsx')
        report = Path(raw['narrative']).read_text(encoding='utf-8')
        self.assertIn('占位值 2_&_', report)
        vouchers = workbook['凭证依据']
        self.assertEqual(vouchers.cell(6, 10).value, '待核')
        progress = workbook['摊销进度']
        self.assertEqual(progress['B5'].value, 1)
        self.assertEqual(progress['B6'].value, 1)
        normalized = self._amort('')
        self._assert_deliverables(normalized, AMORT_SHEETS, '产销核算_摊销核对')
        normalized_report = Path(normalized['narrative']).read_text(encoding='utf-8')
        self.assertNotIn('占位值 2_&_', normalized_report)
        self.assertIn('固定维度为空', normalized_report)


if __name__ == '__main__':
    unittest.main()

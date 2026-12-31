"""Offline output-fixation checks for sales log, inventory balance and inventory detail."""
import csv
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import inventory_balance_output
import reconcile_inventory_detail as inventory_detail
import sales_log_output
from reporting import VERSION


def _write_csv(path, fields, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


class OutputTestBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def assert_reply(self, path):
        text = path.read_text(encoding="utf-8")
        lines = [line for line in text.splitlines() if line.strip()]
        self.assertTrue(3 <= len(lines) <= 8, lines)
        self.assertIn(f"技能版本：{VERSION}", text)
        self.assertIn("—— 小钉自动核对", text)

    def states(self, workbook_path):
        book = load_workbook(workbook_path, data_only=True)
        return {row[0]: row[1] for row in book.active.iter_rows(values_only=True) if row[0]}


class SalesLogOutputTests(OutputTestBase):
    def make_fixture(self, directory, queried_at="2026-12-01T11:38:19+08:00"):
        directory.mkdir(parents=True, exist_ok=True)
        results = {
            "month": "2026-11",
            "queried_at": queried_at,
            "checks": [
                {"rule": "S01", "check": "主核对", "fms_rows": 2, "business_rows": 2,
                 "fms_docs": 1, "business_docs": 1, "fms_qty": "10.000000",
                 "business_qty": "10.000000", "fms_minus_business": "0.000000",
                 "matched_keys": 2, "fms_only_keys": 0, "business_only_keys": 0,
                 "quantity_diff_keys": 0, "status": "通过"},
                {"rule": "S05", "check": "主核对", "fms_rows": 1, "business_rows": 1,
                 "fms_docs": 1, "business_docs": 1, "fms_qty": "3.000000",
                 "business_qty": "2.000000", "fms_minus_business": "1.000000",
                 "matched_keys": 1, "fms_only_keys": 0, "business_only_keys": 0,
                 "quantity_diff_keys": 1, "status": "有差异"},
            ],
            "context": {"S05": {"业务理由56排除数量": 1}},
        }
        (directory / "results.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        _write_csv(directory / "differences.csv", sales_log_output.DIFF_FIELDS, [
            {"rule": "S05", "check": "主核对", "state": "有差异", "doc": "D2", "line": "3",
             "event_date": "2026-11-11", "factory": "F1", "in_wh": "WH1", "wh": "WH1",
             "material": "M1", "unit": "U1", "fms_qty": "3.000000", "business_qty": "2.000000",
             "fms_minus_business": "1.000000"},
        ])
        _write_csv(directory / "factory_warehouse_rollup.csv", sales_log_output.ROLLUP_FIELDS, [
            {"rule": "S01", "dimension": "factory", "code": "F1", "fms_rows": 2,
             "business_rows": 2, "fms_qty": "10.000000", "business_qty": "10.000000",
             "fms_minus_business": "0.000000"},
        ])
        _write_csv(directory / "damage_56_excluded.csv", sales_log_output.EXCLUDED_FIELDS, [
            {"doc": "D3", "line": "4", "event_date": "2026-11-12", "in_wh": "WH1",
             "owner": "O1", "material": "M1", "bad_actual": 1, "reason": "56", "qty": 1},
        ])
        _write_csv(directory / "sales_summary_unit_availability.csv", sales_log_output.UNIT_FIELDS, [
            {"rule": "S01", "unit": "U1", "rows": 2},
        ])
        return directory

    def test_render_sheets_report_and_reply(self):
        source = self.make_fixture(self.out / "sample")
        info = sales_log_output.render(source)
        self.assertEqual(info["stamp"], "20261201")
        self.assertEqual(info["workbook"].name, "2026年11月_产销核算_销售日志核对_20261201.xlsx")
        self.assertEqual(info["sheets"], [
            "核对总览", "S01-S05子核对明细", "差异明细", "按工厂汇总", "S05排除_理由56", "页面子单单位"])
        self.assertTrue(info["workbook"].is_file())
        self.assertTrue(info["narrative"].is_file())
        self.assertTrue(info["reply"].is_file())
        self.assert_reply(info["reply"])
        report = info["narrative"].read_text(encoding="utf-8")
        self.assertIn(VERSION, report)
        self.assertIn("S05 采购货损", report)
        self.assertIn("先查 D2", report)
        states = self.states(info["workbook"])
        self.assertEqual(states["S01 发出商品 · 主核"], "一致")
        self.assertEqual(states["S05 采购货损 · 主核"], "有差异")
        self.assertEqual(states["交易金额、成本及凭证"], "未执行")
        book = load_workbook(info["workbook"], data_only=True)
        self.assertEqual(book["差异明细"]["A3"].value, "S05")
        self.assertEqual(book["S05排除_理由56"]["A3"].value, "D3")

    def test_stamp_override(self):
        source = self.make_fixture(self.out / "sample")
        info = sales_log_output.render(source, stamp="20270102")
        self.assertEqual(info["stamp"], "20270102")
        self.assertEqual(info["workbook"].name, "2026年11月_产销核算_销售日志核对_20270102.xlsx")
        self.assertTrue(info["workbook"].is_file())


class InventoryBalanceOutputTests(OutputTestBase):
    def make_data(self):
        return {
            "month": "2026-10",
            "district": 3,
            "org": "01",
            "book": "A",
            "fiscal_period": "2026.10",
            "queried_at": "2026-11-27T09:00:00+08:00",
            "rollforward": [
                {"metric": "qty", "opening": 10, "income": 5, "delivery": 3,
                 "calculated_closing": 12, "closing": 12, "difference": 0},
                {"metric": "amount", "opening": 100, "income": 50, "delivery": 30,
                 "calculated_closing": 120, "closing": 120, "difference": 0},
            ],
            "stock_cost": {"row_count": 2, "closing_amount": 120},
            "order_type_details": [
                {"order_type": 1, "in_out_type": 0, "row_count": 2, "balance_qty": 10,
                 "balance_amount": 100, "income_qty": 0, "income_amount": 0,
                 "delivery_qty": 0, "delivery_amount": 0},
                {"order_type": 200, "in_out_type": 0, "row_count": 2, "balance_qty": 12,
                 "balance_amount": 120, "income_qty": 0, "income_amount": 0,
                 "delivery_qty": 0, "delivery_amount": 0},
            ],
            "accounting_period": [
                {"close_account_status": 1, "business_date_start": "2026-10-01",
                 "business_date_end": "2026-10-31"},
            ],
            "ledger_rows": [
                {"start_debit": 80, "start_credit": 0, "end_debit": 140, "end_credit": 20},
            ],
            "voucher_occurrence_by_status": [
                {"voucher_status": 3, "row_count": 2, "debit": 60, "credit": 20},
            ],
            "ledger_mode": "正式期末",
            "ledger_net": 120,
            "stock_minus_ledger": 0,
        }

    def test_render_sheets_report_and_reply(self):
        path = self.out / "stock.json"
        path.write_text(json.dumps(self.make_data(), ensure_ascii=False), encoding="utf-8")
        info = inventory_balance_output.render(path)
        self.assertEqual(info["stamp"], "20261127")
        self.assertEqual(info["workbook"].name, "2026年10月_产销核算_存货余额核对_20261127.xlsx")
        self.assertEqual(info["sheets"], ["核对总览", "收发存汇总", "单据类型汇总", "总账与凭证", "口径与限制"])
        self.assertTrue(info["narrative"].is_file())
        self.assertTrue(info["reply"].is_file())
        self.assert_reply(info["reply"])
        report = info["narrative"].read_text(encoding="utf-8")
        self.assertIn(VERSION, report)
        self.assertIn("正式期末", report)
        states = self.states(info["workbook"])
        self.assertEqual(states["收发存数量"], "一致")
        self.assertEqual(states["收发存金额"], "一致")
        self.assertEqual(states["期末金额"], "一致")
        self.assertEqual(states["1403.01 原材料"], "一致")
        self.assertEqual(states["分组发生额及凭证"], "未执行")
        book = load_workbook(info["workbook"], data_only=True)
        self.assertEqual(book["收发存汇总"]["A3"].value, "数量")
        self.assertEqual(book["总账与凭证"]["A3"].value, 80)

    def test_missing_ledger_and_stamp_override(self):
        data = self.make_data()
        data.pop("ledger_rows")
        data.pop("ledger_mode")
        data.pop("ledger_net")
        data.pop("stock_minus_ledger")
        data["status"] = "会计期间或空维度余额行缺失／不唯一"
        path = self.out / "stock.json"
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        info = inventory_balance_output.render(path, out_dir=self.out / "out", stamp="20261231")
        self.assertEqual(info["stamp"], "20261231")
        self.assertEqual(info["workbook"].name, "2026年10月_产销核算_存货余额核对_20261231.xlsx")
        states = self.states(info["workbook"])
        self.assertEqual(states["1403.01 原材料"], "缺数据")


class InventoryDetailOutputTests(OutputTestBase):
    def make_summary(self):
        return {
            "账期": "2026-11",
            "自然月区间": ["2026-11-01", "2026-12-01"],
            "核算区域": [3],
            "左57源行": {"n": "2", "qty": "15.000000"},
            "左166源行": {"n": "2", "qty": "7.000000"},
            "57完工入库": {
                "单据键数": 2, "核算键数": 1, "单据物料数": 2, "核算物料数": 1,
                "单据数量合计": "15.000000", "核算数量合计": "5.000000",
                "数量差合计": "10.000000", "单据金额合计": "150.000000",
                "核算金额合计": "50.000000", "金额差合计": "100.000000",
                "分类": {"一致": 1, "数量差": 0, "金额差": 0,
                         "单据有核算无": 1, "核算有单据无": 0},
            },
            "166领料出库": {
                "单据键数": 2, "核算键数": 1, "单据物料数": 2, "核算物料数": 1,
                "单据数量合计": "7.000000", "核算数量合计": "4.000000",
                "数量差合计": "3.000000", "单据金额合计": "40.000000",
                "核算金额合计": "40.000000", "金额差合计": "0.000000",
                "分类": {"一致": 1, "数量差": 0, "金额差": 0,
                         "单据有核算无": 1, "核算有单据无": 0},
            },
            "取数时间": "2026-12-04T10:40:08",
        }

    def make_diffs(self):
        return [
            {"专项": "57 完工入库", "区域": "3", "仓库": "WH01", "物料": "M2",
             "单据数量": "10.000000", "核算数量": "0", "数量差": "10.000000",
             "单据金额": "100.000000", "核算金额": "0", "金额差": "100.000000",
             "差异类别": "单据有核算无"},
            {"专项": "166 领料出库", "区域": "3", "物料": "M3",
             "单据数量": "3.000000", "核算数量": "0", "数量差": "3.000000",
             "单据金额": "0.000000", "核算金额": "0", "金额差": "0.000000",
             "差异类别": "单据有核算无"},
        ]

    def make_zero_price(self):
        return [
            {"专项": "166 领料出库", "district": "3", "warehouse_code": "WH09",
             "material_code": "M3", "qty": "3.000000", "amt": "0",
             "zero_price_qty": "3.000000", "n": "1"},
        ]

    def test_existing_result_offline_render(self):
        source = self.out / "source"
        source.mkdir()
        (source / "summary.json").write_text(
            json.dumps(self.make_summary(), ensure_ascii=False, indent=2), encoding="utf-8")
        _write_csv(source / "diff_details.csv", inventory_detail.DIFF_FIELDS, self.make_diffs())
        (source / "zero_price_keys.json").write_text(
            json.dumps(self.make_zero_price(), ensure_ascii=False, indent=2), encoding="utf-8")
        target = self.out / "rendered"
        stream = io.StringIO()
        with redirect_stdout(stream):
            code = inventory_detail.main(["--analysis", str(source / "summary.json"), "--out", str(target)])
        self.assertEqual(code, 0)
        workbook = target / "2026年11月_产销核算_存货核算明细核对_20261204.xlsx"
        self.assertTrue(workbook.is_file())
        self.assertIn(workbook.name, stream.getvalue())
        book = load_workbook(workbook, data_only=True)
        self.assertEqual(book.sheetnames, ["核对总览", "57完工入库", "166领料出库", "未入核算物料", "差异明细"])
        self.assertEqual(book["57完工入库"]["A3"].value, "3")
        self.assertEqual(book["57完工入库"]["B3"].value, "WH01")
        self.assertEqual(book["166领料出库"]["A3"].value, "3")
        self.assertEqual(book["未入核算物料"].max_row, 4)
        report = (target / "核对报告.md").read_text(encoding="utf-8")
        self.assertIn(VERSION, report)
        self.assertIn("存货核算明细核对", report)
        self.assertIn("57完工入库 · 数量", report)
        self.assertIn("166领料出库 · 金额", report)
        self.assert_reply(target / "钉钉回复.txt")
        self.assertIn("57 差异键 1 个，166 差异键 1 个，未入核算物料 2 个",
                      (target / "钉钉回复.txt").read_text(encoding="utf-8"))
        self.assertTrue((target / "summary.json").is_file())
        self.assertTrue((target / "diff_details.csv").is_file())
        self.assertTrue((target / "zero_price_keys.json").is_file())

    def test_raw_extraction_offline_analysis(self):
        extract = {
            "month": "2026-11",
            "districts": [3],
            "queried_at": "2026-12-04T10:40:08",
            "raw57": {"n": 2, "qty": "15.000000"},
            "raw166": {"n": 1, "qty": "4.000000"},
            "left57": [
                {"district": 3, "warehouse_code": "WH01", "material_code": "M1",
                 "qty": "5.000000", "amt": "50.000000", "zero_price_qty": "0", "n": 1},
                {"district": 3, "warehouse_code": "WH01", "material_code": "M2",
                 "qty": "10.000000", "amt": "100.000000", "zero_price_qty": "0", "n": 1},
            ],
            "right57": [
                {"district": 3, "warehouse_code": "WH01", "goods_code": "M1",
                 "qty": "5.000000", "amt": "50.000000", "n": 1},
            ],
            "left166": [
                {"district": 3, "material_code": "M1", "qty": "4.000000",
                 "amt": "40.000000", "zero_price_qty": "0", "n": 1},
            ],
            "right166": [
                {"district": 3, "goods_code": "M1", "qty": "4.000000",
                 "amt": "40.000000", "n": 1},
            ],
        }
        source = self.out / "extract.json"
        source.write_text(json.dumps(extract, ensure_ascii=False, indent=2), encoding="utf-8")
        target = self.out / "raw_out"
        stream = io.StringIO()
        with redirect_stdout(stream):
            code = inventory_detail.main(["--analysis", str(source), "--out", str(target)])
        self.assertEqual(code, 0)
        workbook = target / "2026年11月_产销核算_存货核算明细核对_20261204.xlsx"
        self.assertTrue(workbook.is_file())
        summary = json.loads((target / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["57完工入库"]["分类"]["单据有核算无"], 1)
        self.assertEqual(summary["166领料出库"]["分类"]["一致"], 1)
        self.assertEqual(len(json.loads((target / "zero_price_keys.json").read_text(encoding="utf-8"))), 0)
        with (target / "diff_details.csv").open(encoding="utf-8-sig", newline="") as stream_in:
            diffs = list(csv.DictReader(stream_in))
        self.assertEqual(len(diffs), 1)
        self.assertEqual(diffs[0]["专项"], "57 完工入库")
        self.assertEqual(diffs[0]["差异类别"], "单据有核算无")
        self.assert_reply(target / "钉钉回复.txt")
        self.assertIn("57 差异键 1 个，166 差异键 0 个，未入核算物料 1 个",
                      (target / "钉钉回复.txt").read_text(encoding="utf-8"))

    def test_only_select_queries_allowed(self):
        class Cursor:
            def execute(self, sql, params=()):
                raise AssertionError("non-select query must not execute")

        with self.assertRaises(ValueError):
            inventory_detail._query(Cursor(), "DELETE FROM t")


if __name__ == "__main__":
    unittest.main()

"""Offline checks for narrative and DingTalk deliverables of existing specialties."""
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from decimal import Decimal as D
from pathlib import Path

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
import query_supply_chain_status as supply_chain
from other_stock.compare import ENUMS
from production_unit_cost_mom import RESTORED, calculate
from reporting import VERSION


class ExistingDeliverables(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def run_script(self, *args):
        return subprocess.run(
            [sys.executable, "-X", "utf8", "-B", *map(str, args)],
            cwd=ROOT, capture_output=True, text=True,
        )

    def check_deliverables(self, directory, subject):
        narrative_path = directory / "核对报告.md"
        reply_path = directory / "钉钉回复.txt"
        self.assertTrue(narrative_path.is_file())
        self.assertTrue(reply_path.is_file())
        narrative = narrative_path.read_text(encoding="utf-8")
        reply = reply_path.read_text(encoding="utf-8")
        self.assertIn("# ", narrative)
        self.assertIn("核对报告", narrative)
        self.assertIn(f"技能版本：{VERSION}", narrative)
        lines = reply.splitlines()
        self.assertTrue(3 <= len(lines) <= 8, lines)
        self.assertIn(subject, reply)
        self.assertIn(f"技能版本：{VERSION}", reply)
        self.assertEqual(lines[-1], "—— 小钉自动核对")
        self.assertNotIn(str(directory), narrative)
        self.assertNotIn(str(directory), reply)
        return narrative, reply

    def test_production_logs_script(self):
        out = self.tmp / "production"
        out.mkdir()
        row = dict(warehouse_code="W", material_code="M", business_code="0001")
        (out / "fms.json").write_text(
            json.dumps([dict(row, direction="out", qty="1", amount="0")]), encoding="utf-8")
        (out / "finance_in.json").write_text("[]", encoding="utf-8")
        (out / "finance_out.json").write_text(
            json.dumps([dict(row, base_qty="1", cost_price=None)]), encoding="utf-8")
        result = self.run_script(
            "scripts/reconcile_production_logs.py", "--month", "2026-11",
            "--out", out, "--stamp", "20261130")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((out / "生产日志核对.xlsx").is_file())
        self.assertTrue((out / "核对摘要.md").is_file())
        narrative, reply = self.check_deliverables(out, "生产日志")
        self.assertIn("报告日期：2026-11-30", narrative)
        for forbidden in ("生产单位", "基本↔生产单位换算", "IMC"):
            self.assertNotIn(forbidden, narrative)
            self.assertNotIn(forbidden, reply)

    def test_other_stock_script_reuses_frozen_inputs(self):
        out = self.tmp / "other_stock"
        out.mkdir()
        (out / "scope.json").write_text(
            json.dumps({"month": "2026-11", "district": 3}), encoding="utf-8")
        (out / "q21.json").write_text(json.dumps(
            {"month": "2026-11", "documents": [], "imc_materials": [], "vouchers": []}),
            encoding="utf-8")
        configs = [
            {"psi_group_type": enum, "stock_order_type": 0, "in_out_type": 0,
             "stock_reason": -1, "stock_remark": "", "exclude_stock_remark": "",
             "owner_codes": "", "exclude_owner_codes": "", "status": ""}
            for enum in ENUMS
        ]
        (out / "configs.json").write_text(json.dumps(configs), encoding="utf-8")
        for name in ("fms", "warehouses", "owner", "factory_warehouse", "iom", "imc", "transfers"):
            (out / f"{name}.json").write_text("[]", encoding="utf-8")
        (out / "group_coverage.json").write_text("[]", encoding="utf-8")
        result = self.run_script(
            "scripts/reconcile_other_stock.py", "--month", "2026-11", "--district", "3",
            "--out", out, "--analyze-only", "--stamp", "20261130")
        self.assertEqual(result.returncode, 0, result.stderr)
        book_path = out / "2026-11_其他出入库核对.xlsx"
        self.assertTrue(book_path.is_file())
        self.assertTrue((out / "核对摘要.md").is_file())
        self.assertIn("核对总览", load_workbook(book_path).sheetnames)
        narrative, _ = self.check_deliverables(out, "其他出入库日志")
        self.assertIn("报告日期：2026-11-30", narrative)

    def test_production_unit_cost_mom_report_script(self):
        periods = [date(2026, month, 1) for month in (10, 11)]
        dimensions = dict(material_code="A", factory_code="F", warehouse_code="W")
        roots = [
            dict(dimensions, calc_month=month, cost_detail_id=index, status=20,
                 finish_num=D(2), reduce_status=10, stock_cost_price=D(index),
                 total_cost=D(index * 2), **{key: D(0) for key in RESTORED})
            for index, month in enumerate(periods)
        ]
        child = dict(dimensions, calc_month=periods[1], child_code="X-M",
                     send_warehouse_code="W2", pick_num=D(3),
                     pick_material_cost=D(6), reduce_status=10)
        data = calculate(periods, roots, [child])
        data["filters"] = {"工厂": None, "完工仓": None, "成品": None}
        out = self.tmp / "mom"
        out.mkdir()
        source = out / "生产单价环比.json"
        source.write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")
        book_path = out / "生产单价环比.xlsx"
        result = self.run_script(
            "scripts/production_cost_report.py", source, book_path, "--stamp", "20261130")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(book_path.is_file())
        narrative, _ = self.check_deliverables(out, "生产成本单价环比")
        self.assertIn("报告日期：2026-11-30", narrative)
        book = load_workbook(book_path)
        self.assertEqual(book["成品单价环比"]["E2"].value, 1)
        self.assertEqual(book.active["A11"].hyperlink.location, "'成品单价环比'!A2")

    def test_order_status_report_and_excel(self):
        out = self.tmp / "orders"
        out.mkdir()
        item = dict(key="01_other_in", title="其他入库", state="OK", rows=1,
                    scope_rows=3, distinct_documents=1,
                    document_samples=[dict(document_no="001")])
        manifest = dict(month="2026-11", started_at="2026-12-01T00:10:00+08:00",
                        ended_at="2026-12-01T00:11:00+08:00", state="OK",
                        queries=[item], version=VERSION)
        (out / "01_other_in.csv").write_text("document_no\n001\n", encoding="utf-8")
        supply_chain.report(manifest, out, stamp="20261201")
        self.assertTrue((out / "summary.json").is_file())
        self.assertTrue((out / "核查汇总.md").is_file())
        narrative, reply = self.check_deliverables(out, "月底订单状态")
        self.assertIn("报告日期：2026-12-01", narrative)
        self.assertIn("核查汇总.md", reply)
        filename = supply_chain.export_excel(manifest, out)
        manifest["excel_file"] = filename
        self.assertTrue((out / filename).is_file())
        supply_chain.report(manifest, out, stamp="20261201")
        _, reply = self.check_deliverables(out, "月底订单状态")
        self.assertIn("核对总览", reply)
        self.assertIn("有命中", load_workbook(out / filename).active["B5"].value)

    def test_order_status_sql_only_still_writes_deliverables(self):
        out = self.tmp / "orders_sql"
        result = self.run_script(
            "scripts/query_supply_chain_status.py", "--month", "2026-11",
            "--sql-only", "--output", out, "--stamp", "20261130")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((out / "erp-mysql.sql").is_file())
        self.assertTrue((out / "wms-mysql.sql").is_file())
        narrative, reply = self.check_deliverables(out, "月底订单状态")
        self.assertIn("只读 SQL", narrative)
        self.assertIn("报告日期：2026-11-30", narrative)
        self.assertIn("未执行", reply)


if __name__ == "__main__":
    unittest.main()

"""Offline tests for purchase-log and outsourcing frozen deliverables."""
import csv
import gzip
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
from reporting import VERSION


def write_gz(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        json.dump(rows, handle, ensure_ascii=False)


class PurchaseOutsourcingOutput(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.purchase_dir = self.tmp / "extract_purchase"
        self.outsource_dir = self.tmp / "extract_outsource"
        self.build_purchase_fixture()
        self.build_outsource_fixture()

    def run_script(self, *args):
        return subprocess.run(
            [sys.executable, "-X", "utf8", "-B", *map(str, args)],
            cwd=ROOT, capture_output=True, text=True,
        )

    def build_purchase_fixture(self):
        supplier = {
            "supplier_code": "S1", "supplier_name": "测试供应商",
            "group_internal_supplier": 0, "tax_rate": "13",
            "update_time": "2026-10-01 00:00:00",
        }
        write_gz(self.purchase_dir / "warehouse_scope.json.gz", [
            {"warehouse_code": "WH_A", "warehouse_name": "原料仓"},
        ])
        write_gz(self.purchase_dir / "601_suppliers.json.gz", [supplier])
        write_gz(self.purchase_dir / "602_suppliers.json.gz", [supplier])
        write_gz(self.purchase_dir / "601_delivery_plan.json.gz", [
            {"delivery_plan_id": "SL1", "purchase_order_id": "PO1",
             "purchase_line_id": "PL1", "supplier_code": "S1",
             "warehouse_code": "WH_A", "goods_code": "M1", "unit_code": "U1"},
            {"delivery_plan_id": "SL2", "purchase_order_id": "PO2",
             "purchase_line_id": "PL2", "supplier_code": "S1",
             "warehouse_code": "WH_A", "goods_code": "M1", "unit_code": "U1"},
        ])
        srm_601 = [
            {"source_doc": "SRC1", "status": 40, "supplier_code": "S1",
             "warehouse_code": "WH_A", "audit_time": "2026-11-05 10:00:00",
             "store_order_code": "S1", "receive_time": "2026-11-05 10:00:00",
             "arrived_date": "2026-11-05", "source_line": "SL1",
             "purchase_order_id": "PO1", "purchase_line_id": "PL1",
             "warehouse_code": "WH_A", "line_wh": "WH_A", "goods_code": "M1",
             "unit_code": "U1", "receive_num": "10", "actual_receive_num": "10",
             "delivery_num": "10", "reject_num": "0", "gross_price": "113",
             "no_tax_price": "100"},
            {"source_doc": "SRC2", "status": 40, "supplier_code": "S1",
             "warehouse_code": "WH_A", "audit_time": "2026-11-07 10:00:00",
             "store_order_code": "S2", "receive_time": "2026-11-07 10:00:00",
             "arrived_date": "2026-11-07", "source_line": "SL2",
             "purchase_order_id": "PO2", "purchase_line_id": "PL2",
             "warehouse_code": "WH_A", "line_wh": "WH_A", "goods_code": "M1",
             "unit_code": "U1", "receive_num": "5", "actual_receive_num": "5",
             "delivery_num": "5", "reject_num": "0", "gross_price": "113",
             "no_tax_price": "100"},
        ]
        iom_601 = [
            {"stock_doc": "STK1", "source_doc": "SRC1", "status": 3, "order_type": 5,
             "warehouse_code": "WH_A", "owner_code": "OW1", "supplier_code": "S1",
             "billing_time": "2026-11-05 10:00:00", "arrived_time": "2026-11-05 10:00:00",
             "source_line": "SL1", "stock_line": "IL1", "goods_code": "M1",
             "unit_code": "U1", "num": "10", "actual_num": "10",
             "defective_actual_num": "0", "arrive_num": "10",
             "arrive_defective_num": "0", "gross_price": "113", "no_tax_price": "100",
             "cost_price": "100"},
            {"stock_doc": "STK2", "source_doc": "SRC2", "status": 3, "order_type": 5,
             "warehouse_code": "WH_A", "owner_code": "OW9", "supplier_code": "S1",
             "billing_time": "2026-11-07 10:00:00", "arrived_time": "2026-11-07 10:00:00",
             "source_line": "SL2", "stock_line": "IL2", "goods_code": "M1",
             "unit_code": "U1", "num": "5", "actual_num": "5",
             "defective_actual_num": "0", "arrive_num": "5",
             "arrive_defective_num": "0", "gross_price": "113", "no_tax_price": "100",
             "cost_price": "100"},
        ]
        fms_601 = [
            {"head_id": "H1", "psi_group_type": 5, "business_no": "B1",
             "stock_doc": "STK1", "source_doc": "SRC1", "business_date": "2026-11-05 10:00:00",
             "warehouse_code": "WH_A", "in_warehouse_code": "WH_A",
             "out_warehouse_code": "", "supplier_code": "S1", "owner_code": "OW1",
             "factory_code": "F1", "fms_line": "FL1", "goods_code": "M1",
             "unit_code": "U1", "purchase_order_id": "PO1", "purchase_line_id": "PL1",
             "num": "10", "refund_num": "0", "amount": "1130", "refund_amount": "0",
             "no_tax_amount": "1000", "purchase_company_code": "PC"},
        ]
        wms_601 = [
            {"wms_doc": "W1", "source_doc": "SRC1", "warehouse_code": "WH_A",
             "supplier_code": "S1", "audit_time": "2026-11-05 10:00:00",
             "receive_time": "2026-11-05 10:00:00", "status": 30, "inbound_type": 1,
             "wms_line": "WL1", "goods_code": "M1", "unit_code": "U1",
             "receive_num": "10", "inbound_num": "10", "genuine_inbound_num": "10",
             "remnants_inbound_num": "0", "reject_num": "0"},
        ]
        write_gz(self.purchase_dir / "601_srm.json.gz", srm_601)
        write_gz(self.purchase_dir / "601_iom.json.gz", iom_601)
        write_gz(self.purchase_dir / "601_fms.json.gz", fms_601)
        write_gz(self.purchase_dir / "601_wms.json.gz", wms_601)

        srm_602 = [
            {"refund_id": "R1", "refund_status": 40, "supplier_code": "S1",
             "warehouse_code": "WH_A", "owner_code": "OW1",
             "audit_time": "2026-11-06 10:00:00", "stock_order_code": "RS1",
             "delivery_time": "2026-11-06", "receipt_time": "2026-11-06",
             "source_line": "RL1", "line_wh": "WH_A", "line_supplier": "S1",
             "goods_code": "M1", "unit_code": "U1", "deliver_num": "2",
             "actual_receive_num": "2", "gross_price": "113", "no_tax_price": "100"},
        ]
        iom_602 = [
            {"stock_doc": "RS1", "source_doc": "R1", "status": 3, "order_type": 6,
             "warehouse_code": "WH_A", "owner_code": "OW1", "supplier_code": "S1",
             "billing_time": "2026-11-06 10:00:00", "arrived_time": "2026-11-06 10:00:00",
             "source_line": "RL1", "stock_line": "RIL1", "goods_code": "M1",
             "unit_code": "U1", "num": "2", "actual_num": "2",
             "defective_actual_num": "0", "arrive_num": "2",
             "arrive_defective_num": "0", "gross_price": "113", "no_tax_price": "100",
             "cost_price": "100"},
        ]
        fms_602 = [
            {"head_id": "H2", "psi_group_type": 6, "business_no": "B2",
             "stock_doc": "RS1", "source_doc": "R1", "business_date": "2026-11-06 10:00:00",
             "warehouse_code": "WH_A", "in_warehouse_code": "WH_A",
             "out_warehouse_code": "WH_A", "supplier_code": "S1", "owner_code": "OW1",
             "factory_code": "F1", "fms_line": "FL2", "goods_code": "M1",
             "unit_code": "U1", "purchase_order_id": "", "purchase_line_id": "",
             "num": "0", "refund_num": "2", "amount": "0", "refund_amount": "226",
             "no_tax_amount": "200", "purchase_company_code": "PC"},
        ]
        write_gz(self.purchase_dir / "602_srm.json.gz", srm_602)
        write_gz(self.purchase_dir / "602_iom.json.gz", iom_602)
        write_gz(self.purchase_dir / "602_fms.json.gz", fms_602)

    def build_outsource_fixture(self):
        directions = [
            # doc, supplier, party, factory, wh, material, unit, qty, finance 808/807, fms 808/807
            ("RK1", "SUP1", "P1", "F1", "WH1", "M1", "U1", "10", "113", "100", "113", "100"),
            ("RK3", "SUP1", "P1", "F1", "WH1", "M3", "U1", "10", "113", "100", "110", "100"),
            ("RK2", "SUP1", "P1", "F1", "WH1", "M2", "U1", "4", None, None, "0", "0"),
        ]
        finance, iom, fms, bridge = [], [], [], []
        for index, (doc, supplier, party, factory, wh, material, unit, qty,
                    fin808, fin807, f808, f807) in enumerate(directions, 1):
            link_finance = f"FIN{index}"
            link_iom = f"IOM{index}"
            if fin808 is not None:
                finance.append({
                    "doc": doc, "date": "2026-11-10 10:00:00", "party": party,
                    "supplier": supplier, "outsourcing_doc": f"OUT{index}",
                    "factory": factory, "wh": wh, "source": "20",
                    "calc_status": "2", "fail_reason": "",
                    "calc_success_time": "2026-11-10 12:00:00",
                    "head_created": "2026-11-10 09:00:00", "row_id": str(index),
                    "finance_line": link_finance, "material": material,
                    "product_type": "1", "qty": qty,
                    "unit_price_808": "11.3", "amount_808": fin808,
                    "unit_price_807": "10", "amount_807": fin807,
                    "detail_created": "2026-11-10 09:00:00",
                    "detail_updated": "2026-11-10 12:00:00",
                })
            iom.append({
                "doc": doc, "date": "2026-11-10 10:00:00", "supplier": supplier,
                "factory": factory, "wh": wh, "owner": "O1", "source": "20",
                "status": "40", "arrive_time": "2026-11-10 10:00:00",
                "finish_time": "2026-11-10 10:00:00", "iom_line": link_iom,
                "material": material, "product_type": "1", "unit": unit,
                "actual_good": qty, "actual_defective": "0",
                "arrive_good": qty, "arrive_defective": "0",
            })
            fms.append({
                "doc": doc, "date": "2026-11-10 10:00:00", "party": party,
                "seller_party": party, "supplier": supplier, "factory": factory,
                "wh": wh, "owner": "O1", "fms_doc": f"FD{index}", "flow": "X",
                "head_created": "2026-11-11 09:00:00", "fms_line": f"FMS{index}",
                "material": material, "unit": unit, "line_party": party,
                "qty": qty, "amount_807": f807, "amount_808": f808,
                "amount_810": f807, "amount_811": f808,
                "detail_created": "2026-11-11 09:00:00",
                "detail_updated": "2026-11-11 09:00:00",
            })
            bridge.append({
                "doc": doc, "main_doc": "", "effective_doc": doc,
                "finance_line": link_finance, "iom_line": link_iom,
                "factory": factory, "supplier": supplier, "material": material,
                "product_type": "1", "produce_type": "20", "unit": unit,
                "bridge_qty": qty, "date": "2026-11-10 10:00:00",
                "bridge_created": "2026-11-10 10:00:00",
                "bridge_updated": "2026-11-10 10:00:00",
            })
        write_gz(self.outsource_dir / "outsourcing_finance.json.gz", finance)
        write_gz(self.outsource_dir / "outsourcing_iom.json.gz", iom)
        write_gz(self.outsource_dir / "outsourcing_fms.json.gz", fms)
        write_gz(self.outsource_dir / "outsourcing_bridge.json.gz", bridge)

    def check_deliverables(self, directory, subject):
        narrative = (directory / "核对报告.md").read_text(encoding="utf-8")
        reply = (directory / "钉钉回复.txt").read_text(encoding="utf-8")
        self.assertIn("# ", narrative)
        self.assertIn("核对报告", narrative)
        self.assertIn(f"技能版本：{VERSION}", narrative)
        self.assertIn(subject, reply)
        lines = reply.splitlines()
        self.assertTrue(3 <= len(lines) <= 8, lines)
        self.assertIn(f"技能版本：{VERSION}", reply)
        self.assertEqual(lines[-1], "—— 小钉自动核对")
        self.assertNotIn(str(directory), narrative)
        self.assertNotIn(str(directory), reply)
        return narrative, reply

    def test_purchase_log_deliverables(self):
        out = self.tmp / "purchase_out"
        result = self.run_script(
            "scripts/reconcile_purchase_log.py", "--month", "2026-11",
            "--extract-dir", self.purchase_dir,
            "--outsourcing-extract-dir", self.outsource_dir,
            "--out", out, "--stamp", "20261201",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        workbook_path = out / "2026年11月_产销核算_采购日志核对_20261201.xlsx"
        self.assertTrue(workbook_path.is_file())
        book = load_workbook(workbook_path, read_only=True)
        self.assertEqual(book.sheetnames, [
            "核对总览", "采购收退规则汇总", "采购收退差异明细", "货主范围差1行",
            "委外规则汇总", "委外源单明细", "委外差异", "WMS财审与SRM对应", "分供应商汇总",
        ])
        self.assertEqual(len(book.sheetnames), 9)

        summary_path = out / "purchase_outsource" / "summary.csv"
        with summary_path.open(encoding="utf-8-sig") as handle:
            summary = {row["rule"]: row for row in csv.DictReader(handle)}
        self.assertEqual(summary["CG03"]["status"], "待核")
        self.assertEqual(summary["CG04"]["status"], "有差异")
        self.assertEqual(float(summary["CG03"]["finance_value"]), 20.0)
        self.assertEqual(float(summary["CG03"]["iom_value"]), 24.0)
        self.assertEqual(float(summary["CG04"]["fms_minus_finance"]), -3.0)
        self.assertEqual(int(summary["CG04"]["difference_groups"]), 2)

        receipt_summary_path = out / "purchase_receipt_return" / "rule_summary.csv"
        with receipt_summary_path.open(encoding="utf-8-sig") as handle:
            receipt_rows = list(csv.DictReader(handle))
        stages = {(row["rule"], row["stage"]): row for row in receipt_rows}
        self.assertEqual(float(stages[("CG01", "SRM 审核")]["qty"]), 15.0)
        self.assertEqual(float(stages[("CG01", "IOM 匹配 FMS")]["qty"]), 10.0)
        self.assertEqual(float(stages[("CG01", "IOM 范围差")]["qty"]), 5.0)
        self.assertEqual(int(stages[("CG01", "WMS 财审")]["lines"]), 1)
        scope_path = out / "purchase_receipt_return" / "scope_exclusions.csv"
        with scope_path.open(encoding="utf-8-sig") as handle:
            self.assertEqual(len(list(csv.DictReader(handle))), 1)
        with (out / "purchase_outsource" / "unpriced_evidence.csv").open(encoding="utf-8-sig") as handle:
            evidence = list(csv.DictReader(handle))
        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidence[0]["doc"], "RK2")
        self.assertEqual(float(evidence[0]["qty"]), 4.0)

        narrative, reply = self.check_deliverables(out, "采购日志核对")
        self.assertIn("CG01", narrative)
        self.assertIn("CG04", narrative)
        self.assertIn("货主范围差", narrative)
        self.assertIn("有差异", reply)

        second_out = self.tmp / "purchase_out_again"
        rerun = self.run_script(
            "scripts/reconcile_purchase_log.py", "--month", "2026-11",
            "--extract-dir", self.purchase_dir,
            "--outsourcing-extract-dir", self.outsource_dir,
            "--out", second_out, "--stamp", "20261201",
        )
        self.assertEqual(rerun.returncode, 0, rerun.stderr)
        for relative in (
            workbook_path.name, "核对报告.md", "钉钉回复.txt",
            "purchase_receipt_return/rule_summary.json",
            "purchase_outsource/summary.json",
            "purchase_outsource/detail.csv",
        ):
            self.assertEqual((out / relative).read_bytes(), (second_out / relative).read_bytes(), relative)

    def test_purchase_log_without_outsourcing(self):
        out = self.tmp / "purchase_only"
        result = self.run_script(
            "scripts/reconcile_purchase_log.py", "--month", "2026-11",
            "--extract-dir", self.purchase_dir, "--out", out, "--stamp", "20261201",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        book = load_workbook(out / "2026年11月_产销核算_采购日志核对_20261201.xlsx", read_only=True)
        self.assertEqual(len(book.sheetnames), 9)
        narrative, reply = self.check_deliverables(out, "采购日志核对")
        self.assertIn("未提供委外取数", narrative)
        self.assertIn("未执行", reply)

    def test_outsourcing_fee_deliverables(self):
        out = self.tmp / "fee_out"
        result = self.run_script(
            "scripts/reconcile_outsourcing.py", "--month", "2026-11",
            "--extract-dir", self.outsource_dir, "--out", out, "--stamp", "20261201",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        workbook_path = out / "2026年11月_产销核算_委外加工费核对_20261201.xlsx"
        self.assertTrue(workbook_path.is_file())
        book = load_workbook(workbook_path, read_only=True)
        self.assertEqual(book.sheetnames, [
            "核对总览", "专项汇总", "单位汇总", "供应商汇总",
            "分组明细", "差异与未计价明细", "未计价取证",
        ])
        self.assertEqual(len(book.sheetnames), 7)
        with (out / "summary.csv").open(encoding="utf-8-sig") as handle:
            summary = {row["rule"]: row for row in csv.DictReader(handle)}
        self.assertEqual(summary["CG03"]["status"], "待核")
        self.assertEqual(summary["CG04"]["status"], "有差异")
        self.assertEqual(summary["CG05"]["status"], "一致")
        self.assertEqual(float(summary["CG04"]["difference"]), -3.0)
        self.assertEqual(int(summary["CG03"]["difference_groups"]), 1)
        self.assertEqual(int(summary["CG04"]["difference_groups"]), 2)
        with (out / "differences.csv").open(encoding="utf-8-sig") as handle:
            differences = list(csv.DictReader(handle))
        self.assertEqual(len(differences), 2)
        with (out / "unpriced_evidence.csv").open(encoding="utf-8-sig") as handle:
            evidence = list(csv.DictReader(handle))
        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidence[0]["doc"], "RK2")
        narrative, reply = self.check_deliverables(out, "委外加工费核对")
        self.assertIn("CG03", narrative)
        self.assertIn("CG04", narrative)
        self.assertIn("有差异", reply)

        second_out = self.tmp / "fee_out_again"
        rerun = self.run_script(
            "scripts/reconcile_outsourcing.py", "--month", "2026-11",
            "--extract-dir", self.outsource_dir, "--out", second_out, "--stamp", "20261201",
        )
        self.assertEqual(rerun.returncode, 0, rerun.stderr)
        for relative in (
            workbook_path.name, "核对报告.md", "钉钉回复.txt",
            "summary.json", "differences.csv",
        ):
            self.assertEqual((out / relative).read_bytes(), (second_out / relative).read_bytes(), relative)

    def test_stamp_from_extraction_and_override(self):
        for directory in (self.purchase_dir, self.outsource_dir):
            marker = directory / "extracted_at.txt"
            marker.write_text("2026-12-05T09:00:00+08:00", encoding="utf-8")
            self.addCleanup(marker.unlink)
        out = self.tmp / "stamp_out"
        fee = self.run_script(
            "scripts/reconcile_outsourcing.py", "--month", "2026-11",
            "--extract-dir", self.outsource_dir, "--out", out,
        )
        self.assertEqual(fee.returncode, 0, fee.stderr)
        self.assertTrue((out / "2026年11月_产销核算_委外加工费核对_20261205.xlsx").is_file())
        override = self.run_script(
            "scripts/reconcile_outsourcing.py", "--month", "2026-11",
            "--extract-dir", self.outsource_dir, "--out", out, "--stamp", "20261206",
        )
        self.assertEqual(override.returncode, 0, override.stderr)
        self.assertTrue((out / "2026年11月_产销核算_委外加工费核对_20261206.xlsx").is_file())
        purchase = self.run_script(
            "scripts/reconcile_purchase_log.py", "--month", "2026-11",
            "--extract-dir", self.purchase_dir,
            "--outsourcing-extract-dir", self.outsource_dir, "--out", out,
        )
        self.assertEqual(purchase.returncode, 0, purchase.stderr)
        self.assertTrue((out / "2026年11月_产销核算_采购日志核对_20261205.xlsx").is_file())
        purchase_override = self.run_script(
            "scripts/reconcile_purchase_log.py", "--month", "2026-11",
            "--extract-dir", self.purchase_dir,
            "--outsourcing-extract-dir", self.outsource_dir, "--out", out,
            "--stamp", "20261206",
        )
        self.assertEqual(purchase_override.returncode, 0, purchase_override.stderr)
        self.assertTrue((out / "2026年11月_产销核算_采购日志核对_20261206.xlsx").is_file())

    def test_outsourcing_fee_only(self):
        out = self.tmp / "fee_only_out"
        result = self.run_script(
            "scripts/reconcile_outsourcing.py", "--month", "2026-11",
            "--extract-dir", self.outsource_dir, "--out", out,
            "--fee-only", "--stamp", "20261201",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((out / "iom.csv").exists())
        book = load_workbook(out / "2026年11月_产销核算_委外加工费核对_20261201.xlsx", read_only=True)
        self.assertEqual(len(book.sheetnames), 7)
        with (out / "summary.csv").open(encoding="utf-8-sig") as handle:
            summary = {row["rule"]: row for row in csv.DictReader(handle)}
        self.assertEqual(summary["CG03"]["status"], "未执行")
        self.assertEqual(summary["CG04"]["status"], "有差异")
        narrative, reply = self.check_deliverables(out, "委外加工费核对")
        self.assertIn("仅加工费", narrative)
        self.assertIn("未执行", narrative)
        self.assertIn("有差异", reply)


if __name__ == "__main__":
    unittest.main()

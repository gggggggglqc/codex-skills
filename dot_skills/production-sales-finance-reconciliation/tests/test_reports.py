"""Offline business-output checks. These tests never open a database connection."""
import sys
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook, load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import reconcile_production_logs as production
from check_factory_rules import compare as factory_compare
from check_summaries import inventory_report
from other_stock.workbook import build, summarize
from production_cost_report import render
from production_unit_cost_mom import calculate, RESTORED
from query_supply_chain_status import business_result, export_excel, report
from reconcile_inventory_balance import calculate as inventory
from reconcile_sales_log import compare as sales_compare, event
from reporting import Report, VERSION, status, extraction_note


class ReportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def test_distinct_states_and_numbers(self):
        self.assertEqual(status(0),"无可比记录")
        self.assertEqual(status(1),"一致")
        self.assertEqual(status(1,pending=1),"待核")
        self.assertEqual(status(1,missing=1),"缺数据")
        self.assertEqual(status(1,1,1,1),"有差异")
        doc = Report("核对示例","范围说明")
        doc.add("正常","一致","甲 / 乙",0,0,0)
        doc.add("抵消","有差异","甲 / 乙",3,3,0,note="两组超差",detail="差异")
        doc.add("待取","缺数据","甲 / 乙",2)
        wb = Workbook()
        wb.create_sheet("差异")
        doc.excel(wb.active)
        f = self.out/"book.xlsx"
        wb.save(f)
        sheet = load_workbook(f).active
        self.assertIn(VERSION,sheet["A2"].value)
        self.assertIn("抵消",sheet["G5"].value)
        self.assertEqual(sheet["H5"].hyperlink.location,"'差异'!A1")
        self.assertIsNone(sheet["E6"].value)
        self.assertEqual(sheet["F7"].value,0)

    def test_other_stock_scope_and_tolerance(self):
        base = dict(category="双方有数据",iom_rows="1",fms_rows="1",iom_quantity="1",fms_quantity="1",
                    iom_amount="0",fms_amount="0",unit="U")
        self.assertEqual(summarize([], "amount")[:5],("无可比记录",0,None,None,None))
        self.assertEqual(summarize([base],"amount")[0],"一致")
        self.assertEqual(summarize([dict(base, fms_amount=".01")],"amount")[0],"一致")
        self.assertEqual(summarize([dict(base, fms_amount=".02")],"amount")[0],"有差异")
        self.assertEqual(summarize([dict(base, fms_quantity="2")],"amount")[0],"待核")
        self.assertEqual(summarize([dict(base, iom_missing_cost="True")],"amount")[0],"缺数据")
        self.assertEqual(summarize([dict(base, category="仅FMS",iom_rows="0")],"quantity")[0],"待核")
        self.assertIsNone(summarize([base,dict(base,unit="V")],"quantity")[4])

    def test_other_stock_coverage_and_project_receipt(self):
        for name in ("source_log_key_evidence","imc_bucket_evidence","imc_combined_rule_buckets","b_summary"):
            (self.out/f"{name}.csv").write_text("",encoding="utf-8")
        (self.out/"group_coverage.json").write_text('[{"psi_group_type":734,"log_count":1}]')
        doc = dict(district=1,goods_code="M",unit_code="U",order_code="001",warehouse="W",owner_code="O",
                   source=["1","0","1"],target=["1","0","2"])
        evidence = dict(month="2026-11",documents=[doc], imc_materials=[dict(doc,source=["1",None])],
                        vouchers=[dict(single_link=1,merge_link=0,log_id=1,order_code="001",push_status_factory=0,strategy_match=True)])
        wb = build(self.out,"2026-11",3,evidence)
        states = {r[0]:r[1] for r in wb.active.values}
        self.assertEqual(states["Q01–Q20 集团成本 301"],"无可比记录")
        self.assertEqual(states["Q21 公司成本 305"],"有差异")
        self.assertEqual(states["Q21 集团成本 301"],"一致")
        self.assertEqual(states["Q21 自采计价成本"],"缺数据")
        self.assertEqual(states["Q21 自采凭证"],"待核")
        self.assertEqual(states["分组 734"],"未执行")
        for tab in ("编号与来源","数量核对","成本核对","IMC成本核对"):
            self.assertEqual(sum(r[0]=="Q21" for r in wb[tab].values),1)
        self.assertEqual(wb["编号与来源"].max_row,22)

    def test_production_missing_price_and_zero(self):
        production.OUT = self.out
        production.START,production.END = date(2026,11,1),date(2026,12,1)
        row = dict(warehouse_code="W",material_code="M",business_code="0001")
        production.dump("finance_in",[])
        production.dump("finance_out",[dict(row,base_qty="1",cost_price=None)])
        production.dump("fms",[dict(row,direction="out",qty="1",amount="0")])
        production.analyze()
        wb = load_workbook(self.out/"生产日志核对.xlsx")
        states = {r[0]:r[1] for r in wb.active.values}
        self.assertEqual(states["P01 完工入库 · 数量"],"无可比记录")
        self.assertEqual(states["P02 领料出库 · 数量"],"一致")
        self.assertEqual(states["P02 领料出库 · 金额"],"缺数据")
        self.assertIsNone(wb["差异与待核"]["I2"].value)
        self.assertEqual(wb["差异与待核"]["J2"].value,0)
        self.assertNotIn("IMC",(self.out/"核对摘要.md").read_text(encoding="utf-8"))

    def test_finished_zero_base_and_children(self):
        periods = [date(2026,m,1) for m in (10,11)]
        dimensions = dict(material_code="A",factory_code="F",warehouse_code="W")
        roots = [dict(dimensions,calc_month=month,cost_detail_id=i,status=20,finish_num=Decimal(2),
                      reduce_status=10,stock_cost_price=Decimal(i),total_cost=Decimal(i*2),
                      **{k:Decimal(0) for k in RESTORED}) for i,month in enumerate(periods)]
        child = dict(dimensions,calc_month=periods[1],child_code="X-M",send_warehouse_code="W2",
                     pick_num=Decimal(3),pick_material_cost=Decimal(6),reduce_status=10)
        data = calculate(periods,roots,[child])
        render(data,self.out/"cost.xlsx")
        wb = load_workbook(self.out/"cost.xlsx")
        self.assertEqual(wb["成品单价环比"]["E2"].value,1)
        self.assertIsNone(wb["成品单价环比"]["F2"].value)
        self.assertEqual(wb["下级领用环比"]["B2"].value,"X-M")
        self.assertEqual(wb["下级领用环比"]["F2"].value,"仅本月领用")
        self.assertEqual(wb.active["A11"].hyperlink.location,"'成品单价环比'!A2")
        self.assertEqual(wb.active["G7"].value,1)

    def test_order_status(self):
        item = dict(key="01_other_in",title="其他入库",state="OK",rows=1,scope_rows=3,
                    document_samples=[dict(document_no="001")])
        self.assertIn("有命中",business_result(item))
        self.assertEqual(business_result(dict(item,rows=0)),"未命中条件")
        self.assertEqual(business_result(dict(item,state="ERROR")),"取数失败")
        self.assertIn("未执行",business_result(dict(item,state="EXPLAIN_ONLY")))
        (self.out/"01_other_in.csv").write_text("document_no\n001\n",encoding="utf-8")
        man = dict(month="2026-11",started_at="2026-12-01",state="OK",version=VERSION,queries=[item])
        report(man,self.out)
        book = load_workbook(self.out / export_excel(man,self.out))
        self.assertIn("有命中",book.active["B5"].value)
        self.assertEqual(book.active["G5"].value,"001")
        self.assertEqual(book.active["H5"].value,"OK")

    def test_missing_sales_quantity(self):
        row = dict(event_date="2026-11-10",doc="1",line="2")
        details = []
        result = sales_compare("S01","主核对",[event(row,0,"qty")],[event(dict(row,qty="0"),0,"qty")],
                               ("doc","line"),details)
        self.assertEqual(result["status"],"缺数据")
        self.assertIsNone(details[0]["fms_qty"])

    def test_duplicate_factory_row(self):
        row = dict(source="cost_root",factory_code="A",warehouse_code="W",material_code="M",row_id="01",metric="2")
        result = factory_compare(4,[dict(row),dict(row)],[dict(row)])[0]
        self.assertEqual(result["status"],"REVIEW")
        self.assertIsNone(result["diff"])
        self.assertIsNone(result["left_value"])

    def test_inventory_and_extract(self):
        data = inventory([],dict(closing_amount=0),[dict(close_account_status=0)],
                         [dict(start_debit=0,start_credit=0)],[])
        self.assertNotIn("ledger_net",data)
        inventory_report(dict(data,month="2026-11",district=1,org="01",book="A",fiscal_period="2026.08"),self.out/"stock.json")
        self.assertIn("缺数据",(self.out/"stock.摘要.md").read_text(encoding="utf-8"))
        extraction_note(self.out,"采购","2026-11","仓库","核对来源","WMS")
        self.assertIn("仅取数",(self.out/"取数说明.md").read_text(encoding="utf-8"))



class DeliverableTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def test_overview_links_to_later_sheet(self):
        from deliverables import overview, save, sheet, workbook
        from reporting import Report
        report = Report("示例核对", "范围说明")
        report.add("甲", "一致", "左 / 右", 1, 1, 0, detail="明细")
        book = workbook()
        overview(book, report)
        sheet(book, "明细", ["项目", "值"], [["甲", 1]])
        path = save(book, self.out / "book.xlsx")
        ws = load_workbook(path)["核对总览"]
        self.assertEqual(ws["H5"].hyperlink.location, "'明细'!A1")

    def test_workbook_bytes_are_deterministic(self):
        from deliverables import save, sheet, workbook
        paths = []
        for name in ('a.xlsx', 'b.xlsx'):
            book = workbook()
            sheet(book, '明细', ['项目', '值'], [['甲', Decimal('1.50')]])
            paths.append(save(book, self.out / name))
        self.assertEqual(paths[0].read_bytes(), paths[1].read_bytes())
        stamped = []
        for name in ('甲_20261231.xlsx', '乙_20261231.xlsx'):
            book = workbook()
            sheet(book, '明细', ['项目', '值'], [['甲', Decimal('1.50')]])
            stamped.append(save(book, self.out / name))
        self.assertEqual(stamped[0].read_bytes(), stamped[1].read_bytes())

    def test_merge_reports_and_reply(self):
        from deliverables import merge_reports, month_label, reply_text, standard_xlsx
        from reporting import Report
        first = Report("甲专项", "范围甲")
        first.add("8 领料取价 · 财务领料", "一致", "实际 / 应取", 1, 1, 0, detail="rule8.csv")
        second = Report("乙专项", "范围乙")
        second.add("9 实际还原 A", "一致", "产出 / 投入", 2, 2, 0, detail="rule9.csv")
        merged = merge_reports("2026年11月 生产成本专项核对", "联查范围", [first, second])
        self.assertEqual([row[0] for row in merged.ordered()],
                         ["8 领料取价 · 财务领料", "9 实际还原 A"])
        reply = reply_text(merged, "2026-11", "生产成本专项核对", tab="各专项工作簿核对总览")
        self.assertIn("2026年11月 生产成本专项核对核对完成", reply)
        self.assertIn("各专项工作簿核对总览", reply)
        self.assertEqual(month_label("2026-11"), "2026年11月")
        self.assertEqual(standard_xlsx("2026-11", "固资核对", "20261231"),
                         "2026年11月_产销核算_固资核对_20261231.xlsx")

if __name__ == "__main__":
    unittest.main()

"""Exercise real IOM summary and detail queries with domestic and cross-border fixtures."""
import importlib
import sqlite3
import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


class Cursor:
    def __init__(self, db):
        self.cur = db.cursor()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.cur.close()

    def execute(self, sql, params):
        sql = sql.replace("STRAIGHT_JOIN", "JOIN").replace("%%", "%").replace("%s", "?")
        self.cur.execute(sql, params)

    def fetchall(self):
        return [dict(row) for row in self.cur.fetchall()]


class Connection:
    def __init__(self, db):
        self.db = db

    def cursor(self, *args):
        return Cursor(self.db)


class IomGroupScopeTest(unittest.TestCase):
    def setUp(self):
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)
        db.execute("ATTACH ':memory:' AS erp_iom")
        db.execute("ATTACH ':memory:' AS oms_product")
        db.execute("ATTACH ':memory:' AS oms_business")
        db.executescript("""
        CREATE TABLE oms_product.warehouse (
            warehouse_code TEXT, warehouse_name TEXT, warehouse_use_type INT, accounting_organization INT
        );
        CREATE TABLE oms_product.produce_factory_warehouse (
            warehouse_code TEXT, factory_code TEXT
        );
        CREATE TABLE oms_business.owner (code TEXT, name TEXT);
        INSERT INTO oms_product.warehouse VALUES
            ('WH0979','佳仓',2,1),('FBA','跨境仓',4,3),('TRANSIT','货代中转仓',4,1),
            ('OVERSEA','海外仓',8,0);
        CREATE TABLE erp_iom.allocation (
            allocation_order_id TEXT, source_warehouse_code TEXT, target_warehouse_code TEXT,
            final_target_warehouse_code TEXT, allot_type INT
        );
        INSERT INTO erp_iom.allocation VALUES
            ('ROUTE-IN','TRANSIT','WH0979','',0),
            ('ROUTE-OUT','WH0979','OVERSEA','',0);
        CREATE TABLE erp_iom.stock_order (
            stock_order_code TEXT, warehouse_code TEXT, billing_time TEXT, in_out_type INT,
            order_type INT, reason INT, source_order_id TEXT, owner_code TEXT
        );
        CREATE TABLE erp_iom.stock_order_detail (
            stock_order_code TEXT, goods_code TEXT, actual_num INT, defective_actual_num INT,
            arrive_num INT, arrive_defective_num INT
        );
        INSERT INTO erp_iom.stock_order VALUES
            ('PRK-D','WH0979','2026-11-05 10:00:00',1,5,0,NULL,'OW0001'),
            ('PRK-X','FBA','2026-11-05 10:00:00',1,5,0,NULL,'OW0001'),
            ('R-D','WH0979','2026-11-05 10:00:00',1,1,0,NULL,'OW0001'),
            ('R-X','FBA','2026-11-05 10:00:00',1,1,0,NULL,'OW0001'),
            ('R-T','WH0979','2026-11-05 10:00:00',1,2,0,'ROUTE-IN','OW0001'),
            ('C-D','WH0979','2026-11-05 10:00:00',2,1,0,NULL,'OW0001'),
            ('C-X','FBA','2026-11-05 10:00:00',2,1,0,NULL,'OW0001'),
            ('C-T','WH0979','2026-11-05 10:00:00',2,16,0,'ROUTE-OUT','OW0001');
        INSERT INTO erp_iom.stock_order_detail
            SELECT stock_order_code,'SKU',3,0,3,0 FROM erp_iom.stock_order;
        CREATE TABLE erp_iom.delivery_order (
            delivery_order_id TEXT, order_id TEXT, warehouse_code TEXT, order_status INT,
            warehouse_delivery_time TEXT
        );
        CREATE TABLE erp_iom.sub_delivery_order (delivery_order_id TEXT, goods_code TEXT, goods_num INT);
        INSERT INTO erp_iom.delivery_order VALUES
            ('D','OD','WH0979',7,'2026-11-05 10:00:00'),
            ('X','OX','FBA',7,'2026-11-05 10:00:00');
        INSERT INTO erp_iom.sub_delivery_order VALUES ('D','SKU',3),('X','SKU',3);
        CREATE TABLE erp_iom.return_order (
            return_order_id TEXT, warehouse_code TEXT, arrive_time TEXT, order_status INT
        );
        CREATE TABLE erp_iom.return_order_detail (
            return_order_id TEXT, goods_code TEXT, arrive_num INT, arrive_imperfect_num INT
        );
        INSERT INTO erp_iom.return_order VALUES
            ('RET-D','WH0979','2026-11-05 10:00:00',40),
            ('RET-X','FBA','2026-11-05 10:00:00',40);
        INSERT INTO erp_iom.return_order_detail VALUES ('RET-D','SKU',3,0),('RET-X','SKU',3,0);
        CREATE TABLE erp_iom.no_order_inbound_order (
            inbound_order_code TEXT, warehouse_code TEXT, arrive_time TEXT, status INT
        );
        CREATE TABLE erp_iom.sub_no_order_inbound_order (
            inbound_order_code TEXT, goods_code TEXT, arrive_num INT, arrive_defective_num INT
        );
        INSERT INTO erp_iom.no_order_inbound_order VALUES
            ('NR-D','WH0979','2026-11-05 10:00:00',10),
            ('NR-X','FBA','2026-11-05 10:00:00',10);
        INSERT INTO erp_iom.sub_no_order_inbound_order VALUES ('NR-D','SKU',3,0),('NR-X','SKU',3,0);
        """)
        self.conn = Connection(db)

    def test_all_six_summary_and_detail_queries_apply_same_group_scope(self):
        start, end = "2026-11-01 00:00:00", "2026-11-30 23:59:59"
        cases = [
            ("purchase_in_stock_reconcile", "fetch_iom_summary", "fetch_iom_detail", "PRK-D"),
            ("other_in_stock_reconcile", "fetch_right_summary", "fetch_right_detail", "R-D"),
            ("other_out_stock_reconcile", "fetch_right_summary", "fetch_right_detail", "C-D"),
            ("return_income_reconcile", "fetch_right_summary", "fetch_right_detail", "RET-D"),
            ("no_order_return_reconcile", "fetch_right_summary", "fetch_right_detail", "NR-D"),
            ("sales_outbound_reconcile", "fetch_right_summary", "fetch_right_detail", "OD"),
        ]
        for module_name, summary_name, detail_name, expected_order in cases:
            with self.subTest(module=module_name):
                module=importlib.import_module(module_name)
                summary=getattr(module,summary_name)(self.conn,start,end)
                self.assertEqual({("WH0979","SKU"): Decimal("3")},summary)
                detail_args=[self.conn,start,end,[("WH0979","SKU"),("FBA","SKU")],100]
                if module_name == "sales_outbound_reconcile":
                    detail_args.append(1)
                detail=getattr(module,detail_name)(*detail_args)
                self.assertEqual({(expected_order,"SKU"): Decimal("3")},detail)


if __name__ == "__main__":
    unittest.main()

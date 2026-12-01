"""项目组自采 order_type=1/reason=6：工厂业务仓库归其他入库，集团业务仓库归采购。"""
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


class ProjectTeamPurchaseRoutingTest(unittest.TestCase):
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
        INSERT INTO oms_product.warehouse VALUES
            ('FAC','兴平工厂仓',5,1),('GRP','集团普通仓',1,2),('OW','兴平生产委外仓',1,2);
        CREATE TABLE oms_product.produce_factory_warehouse (warehouse_code TEXT, factory_code TEXT);
        INSERT INTO oms_product.produce_factory_warehouse VALUES ('FAC','GC0115'),('GRP','GC0115');
        CREATE TABLE oms_business.owner (code TEXT, name TEXT);
        INSERT INTO oms_business.owner VALUES ('OW0001','常规'),('OW0099','耗材');
        CREATE TABLE erp_iom.allocation (
            allocation_order_id TEXT, source_warehouse_code TEXT, target_warehouse_code TEXT,
            final_target_warehouse_code TEXT, allot_type INT
        );
        CREATE TABLE erp_iom.stock_order (
            stock_order_code TEXT, warehouse_code TEXT, billing_time TEXT, in_out_type INT,
            order_type INT, reason INT, source_order_id TEXT, owner_code TEXT
        );
        CREATE TABLE erp_iom.stock_order_detail (
            stock_order_code TEXT, goods_code TEXT, actual_num INT, defective_actual_num INT,
            arrive_num INT, arrive_defective_num INT
        );
        INSERT INTO erp_iom.stock_order VALUES
            ('RS-FAC','FAC','2026-11-05 10:00:00',1,1,6,NULL,'OW0001'),
            ('RS-GRP','GRP','2026-11-05 10:00:00',1,1,6,NULL,'OW0001'),
            ('RS-CON','GRP','2026-11-05 10:00:00',1,1,6,NULL,'OW0099'),
            ('RS-OW','OW','2026-11-05 10:00:00',1,1,6,NULL,'OW0001'),
            ('RS-R2','FAC','2026-11-05 10:00:00',1,1,2,NULL,'OW0001');
        INSERT INTO erp_iom.stock_order_detail VALUES
            ('RS-FAC','SKU',5,0,5,0),('RS-GRP','SKU',5,0,5,0),('RS-CON','SKU',5,0,5,0),
            ('RS-OW','SKU',5,0,5,0),('RS-R2','SKU',5,0,5,0);
        """)
        self.conn = Connection(db)
        self.start, self.end = "2026-11-01 00:00:00", "2026-11-30 23:59:59"

    def test_factory_scene_goes_to_other_in_only(self):
        module = importlib.import_module("other_in_stock_reconcile")
        summary = module.fetch_right_summary(self.conn, self.start, self.end)
        self.assertEqual(
            {("FAC", "SKU"): Decimal("5"), ("GRP", "SKU"): Decimal("5"), ("OW", "SKU"): Decimal("5")},
            summary,
        )

    def test_group_scene_goes_to_purchase_only(self):
        module = importlib.import_module("purchase_in_stock_reconcile")
        summary = module.fetch_iom_summary(self.conn, self.start, self.end)
        self.assertEqual(
            {("GRP", "SKU"): Decimal("5"), ("FAC", "SKU"): Decimal("5")},
            summary,
        )

    def test_reason_two_stays_in_purchase(self):
        module = importlib.import_module("other_in_stock_reconcile")
        detail = module.fetch_right_detail(self.conn, self.start, self.end, [("FAC", "SKU")], 10)
        self.assertEqual({("RS-FAC", "SKU"): Decimal("5")}, detail)


if __name__ == "__main__":
    unittest.main()

import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

try:
    from reconcile_scope import group_warehouse, group_transfer, exclude_other_fms_transfer, excluded_gbsa
except ModuleNotFoundError:
    def group_warehouse(alias):
        return "1"

    def group_transfer(stock, allocation):
        return "1"

    def exclude_other_fms_transfer(code):
        return "1"

    def excluded_gbsa(sales):
        return "0"


class GroupScopeTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        for schema in ("erp_iom", "oms_product", "oms_ops"):
            self.db.execute(f"ATTACH ':memory:' AS {schema}")
        self.db.executescript("""
            CREATE TABLE oms_product.warehouse (
                warehouse_code TEXT, warehouse_name TEXT, warehouse_use_type INT,
                accounting_organization INT, warehouse_type INT
            );
            CREATE TABLE erp_iom.stock_order (
                stock_order_code TEXT, order_type INT, in_out_type INT,
                warehouse_code TEXT, source_order_id TEXT
            );
            CREATE TABLE erp_iom.allocation (
                allocation_order_id TEXT, source_warehouse_code TEXT,
                target_warehouse_code TEXT, final_target_warehouse_code TEXT
            );
            CREATE TABLE oms_ops.trade_order (order_id TEXT, inner_status INT, warehouse_code TEXT);
            CREATE TABLE erp_iom.delivery_order (order_id TEXT, order_status INT);
        """)

    def test_group_warehouse_preserves_domestic_and_unmatched_warehouses(self):
        self.db.executescript("""
            INSERT INTO oms_product.warehouse VALUES
                ('NORMAL','集团仓',1,1,2),('WH0979','佳仓',2,1,2),
                ('DOMCROSS','跨境自营仓',1,1,3),('UNKNOWN','未确认',NULL,NULL,NULL),
                ('FBACROSS','亚马逊FBA仓',4,3,3),('OVERSEA','海外仓',8,0,3),
                ('TRANSIT','货代中转仓（欧线）',4,0,3);
        """)
        rows = self.db.execute(f"""
            SELECT w.warehouse_code FROM oms_product.warehouse w
            WHERE {group_warehouse('w')} ORDER BY w.warehouse_code
        """).fetchall()
        self.assertEqual([('DOMCROSS',),('NORMAL',),('UNKNOWN',),('WH0979',)], rows)

    def test_cross_border_transfer_routes_are_excluded_from_both_sources(self):
        self.db.executescript("""
            INSERT INTO oms_product.warehouse VALUES
                ('CN','集团仓',1,1,2), ('T','货代中转仓（欧线）',4,0,3),
                ('GL','海外仓',8,0,3),('FBA','FBA',4,3,3);
            INSERT INTO erp_iom.allocation VALUES
                ('source-transit','T','',''), ('domestic','CN','CN',''),
                ('final-overseas','CN','CN','GL'), ('fba-target','CN','FBA','');
            INSERT INTO erp_iom.stock_order VALUES
                ('exclude-actual',2,1,'GL','unknown'),
                ('exclude-source',2,1,'CN','source-transit'),
                ('exclude-final',2,1,'CN','final-overseas'),
                ('exclude-outbound',16,2,'CN','fba-target'),
                ('keep-domestic',2,1,'CN','domestic'),
                ('keep-other-type',9,1,'CN','source-transit'),
                ('keep-unmatched',2,1,'CN','unknown');
        """)
        iom = self.db.execute(f"""
            SELECT so.stock_order_code FROM erp_iom.stock_order so
            LEFT JOIN erp_iom.allocation a ON a.allocation_order_id=so.source_order_id
            LEFT JOIN oms_product.warehouse w ON w.warehouse_code=so.warehouse_code
            WHERE {group_warehouse('w')} AND {group_transfer('so', 'a')}
            ORDER BY so.stock_order_code
        """).fetchall()
        self.assertEqual([('keep-domestic',),('keep-other-type',),('keep-unmatched',)],iom)
        fms = self.db.execute(f"""
            SELECT r.stock_order_code FROM erp_iom.stock_order r
            LEFT JOIN oms_product.warehouse w ON w.warehouse_code=r.warehouse_code
            WHERE {group_warehouse('w')} AND {exclude_other_fms_transfer('r.stock_order_code')}
            ORDER BY r.stock_order_code
        """).fetchall()
        self.assertEqual([('keep-domestic',),('keep-other-type',),('keep-unmatched',)],fms)

    def test_only_shipped_zero_quantity_blank_warehouse_gbsa_is_excluded(self):
        self.db.executescript("""
            CREATE TABLE sales (
                business_code TEXT, psi_group_type INT, psi_data_from_type INT,
                actual_num INT, out_warehouse_code TEXT
            );
            INSERT INTO sales VALUES
                ('exclude-common',102,1,0,''),
                ('exclude-factory',402,1,0,NULL),
                ('keep-staged',102,1,0,''),
                ('keep-non-gbsa',108,1,0,''),
                ('keep-warehouse',402,1,0,'WH0979'),
                ('keep-iom',402,1,0,''),
                ('keep-positive',402,1,1,''),
                ('keep-null',402,1,NULL,'');
            INSERT INTO oms_ops.trade_order VALUES
                ('exclude-common',10,''),('exclude-factory',10,NULL),
                ('keep-staged',7,''),('keep-non-gbsa',10,''),
                ('keep-warehouse',10,'WH0979'),('keep-iom',10,''),
                ('keep-positive',10,''),('keep-null',10,'');
            INSERT INTO erp_iom.delivery_order VALUES ('keep-iom',7);
        """)
        rows = self.db.execute(f"""
            SELECT ps.business_code FROM sales ps WHERE {excluded_gbsa('ps')} ORDER BY ps.business_code
        """).fetchall()
        self.assertEqual([('exclude-common',),('exclude-factory',)],rows)


if __name__ == "__main__":
    unittest.main()

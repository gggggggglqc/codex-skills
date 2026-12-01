import sqlite3
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from fms_source_reconcile import FmsDataset, source_queries


class PurchaseRefundGroupsTest(unittest.TestCase):
    def test_refund_quantity_and_direction_are_specific_to_each_source(self):
        with sqlite3.connect(":memory:") as db:
            db.row_factory = sqlite3.Row
            db.execute("ATTACH ':memory:' AS fms_cost")
            db.execute("ATTACH ':memory:' AS oms_product")
            db.execute("""
                CREATE TABLE oms_product.warehouse (
                    warehouse_code TEXT, accounting_organization INT,
                    warehouse_use_type INT, warehouse_name TEXT
                )
            """)
            db.execute("INSERT INTO oms_product.warehouse VALUES ('WH001', 1, 1, '集团仓')")
            for source, table in (("common", "psi_purchase_record"),
                                  ("factory", "psi_factory_purchase_record")):
                db.execute(f"""
                    CREATE TABLE fms_cost.{table} (
                        business_no TEXT, stock_order_code TEXT, warehouse_code TEXT,
                        business_date TEXT, psi_group_type INT
                    )
                """)
                db.execute(f"""
                    CREATE TABLE fms_cost.{table}_detail (
                        business_no TEXT, goods_code TEXT, refund_num INT, num INT
                    )
                """)
                for group in (6, 202, 252, 602, 999):
                    order = f"{source}-{group}"
                    db.execute(f"INSERT INTO fms_cost.{table} VALUES (?, ?, 'WH001', '2026-11-01', ?)",
                               (order, order, group))
                    db.execute(f"INSERT INTO fms_cost.{table}_detail VALUES (?, ?, 9, 2)",
                               (order, str(group)))

            with patch("fms_source_reconcile._columns", return_value={"warehouse_code"}):
                queries = source_queries(None, SimpleNamespace(), "purchase")
            expected_refunds = {"common": {6, 202, 252}, "factory": {6, 602}}
            dataset = FmsDataset("purchase")
            self.addCleanup(dataset.close)
            for source, sql, params, _ in queries:
                sqlite_sql = sql.replace("%s", "?").replace("%%", "%")
                sqlite_sql = sqlite_sql.replace(
                    "GROUP BY order_code, goods_code, direction, warehouse_code, unit_code, business_date, psi_group_type, ownership",
                    "GROUP BY 1, 2, 3, 4, 5, 7, 8, 9",
                )
                rows = db.execute(sqlite_sql,
                                  ["2026-11-01", "2026-11-30", *params]).fetchall()
                self.assertEqual(len(rows), 5)
                for raw in rows:
                    row = dict(raw)
                    group = row["psi_group_type"]
                    with self.subTest(source=source, group=group):
                        self.assertEqual("out" if group in expected_refunds[source] else "in", row["direction"])
                        self.assertEqual(9 if group in expected_refunds[source] else 2, row["total_num"])
                dataset.add(source, (dict(row) for row in rows))

            self.assertEqual(Decimal("9"), dataset.detail([("WH001", "252")])[("common-252", "252")])
            self.assertEqual(Decimal("2"), dataset.detail([("WH001", "252")])[("factory-252", "252")])


if __name__ == "__main__":
    unittest.main()

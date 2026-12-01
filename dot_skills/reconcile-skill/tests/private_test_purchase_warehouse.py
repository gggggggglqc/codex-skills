import re
import sqlite3
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from fms_source_reconcile import source_queries


class PurchaseWarehouseTest(unittest.TestCase):
    def test_purchase_sources_use_directional_warehouse_with_legacy_fallback(self):
        with sqlite3.connect(":memory:") as db:
            db.execute(
                "CREATE TABLE samples (id INT, warehouse_code TEXT, in_warehouse_code TEXT, out_warehouse_code TEXT)"
            )
            db.executemany(
                "INSERT INTO samples VALUES (?, ?, ?, ?)",
                [(1, "", "WH0979", ""), (2, "", "", "WH0468"),
                 (3, "WH0171", "", None), (4, "WH0171", "WH0470", ""), (5, "", "", "")],
            )
            with patch("fms_source_reconcile._columns", return_value={
                "warehouse_code", "in_warehouse_code", "out_warehouse_code"
            }):
                queries = source_queries(None, SimpleNamespace(), "purchase")
            for source, sql, _, _ in queries:
                with self.subTest(source=source):
                    projection = re.search(r" AS direction, (.+?) AS warehouse_code,", sql).group(1)
                    actual = db.execute(f"SELECT {projection} FROM samples r ORDER BY id").fetchall()
                    self.assertEqual(
                        actual, [("WH0979",), ("WH0468",), ("WH0171",), ("WH0470",), ("",)]
                    )

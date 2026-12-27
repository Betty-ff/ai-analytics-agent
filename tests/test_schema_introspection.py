import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.sql_rag.schema_introspection import build_schema_context


class SchemaIntrospectionTests(unittest.TestCase):
    def _make_db(self, path: Path, table: str = "sales"):
        conn = sqlite3.connect(path)
        try:
            conn.execute(
                f'CREATE TABLE "{table}" ('
                "order_id TEXT, order_date TEXT, total_amount REAL, returned INTEGER)"
            )
            conn.execute(
                f'INSERT INTO "{table}" VALUES (?, ?, ?, ?)',
                ("o1", "2026-01-01", 12.5, 0),
            )
            conn.commit()
        finally:
            conn.close()

    def test_builds_schema_for_sales_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "wide.db"
            self._make_db(db)
            card = json.loads(build_schema_context(db))
            self.assertIn("sales", card["tables"])
            self.assertEqual(
                list(card["tables"]["sales"]["columns"]),
                ["order_id", "order_date", "total_amount", "returned"],
            )
            self.assertEqual(card["sample_rows"][0]["order_id"], "o1")
            self.assertTrue(card["few_shot_examples"])

    def test_falls_back_to_first_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "other.db"
            self._make_db(db, table="orders")
            card = json.loads(build_schema_context(db))
            self.assertIn("orders", card["tables"])
            self.assertIn("orders", card["tables"])

    def test_missing_database_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "missing.db"
            with self.assertRaises(ValueError):
                build_schema_context(db)


if __name__ == "__main__":
    unittest.main()

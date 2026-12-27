import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.sql_rag.query_tool import run_approved_sql
from app.sql_rag.sql_guard import SQLGuardError


class ApprovedQueryToolTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "query_tool_test.db"
        connection = sqlite3.connect(self.db_path)
        connection.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
        connection.executemany(
            "INSERT INTO items (name) VALUES (?)",
            [("alpha",), ("beta",), ("gamma",)],
        )
        connection.commit()
        connection.close()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_returns_structured_result_for_approved_select(self):
        sql = "SELECT id, name FROM items ORDER BY id"

        result = run_approved_sql(self.db_path, sql, max_rows=5)

        self.assertEqual(result["columns"], ["id", "name"])
        self.assertEqual(result["rows"], [(1, "alpha"), (2, "beta"), (3, "gamma")])
        self.assertFalse(result["truncated"])
        self.assertEqual(result["row_count"], 3)
        self.assertEqual(result["sql"], sql)

    def test_marks_result_as_truncated_when_row_limit_is_reached(self):
        result = run_approved_sql(
            self.db_path,
            "SELECT name FROM items ORDER BY id",
            max_rows=2,
        )

        self.assertEqual(result["rows"], [("alpha",), ("beta",)])
        self.assertTrue(result["truncated"])
        self.assertEqual(result["row_count"], 2)

    def test_rejects_write_statement(self):
        with self.assertRaises(SQLGuardError):
            run_approved_sql(self.db_path, "DELETE FROM items")

    def test_rejects_empty_sql(self):
        with self.assertRaisesRegex(SQLGuardError, "不能为空"):
            run_approved_sql(self.db_path, "   ")

    def test_rejects_invalid_row_limit(self):
        with self.assertRaisesRegex(ValueError, "max_rows"):
            run_approved_sql(self.db_path, "SELECT * FROM items", max_rows=0)


if __name__ == "__main__":
    unittest.main()

import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.sql_rag.sql_guard import SQLGuardError, execute_readonly_query, validate_readonly_sql


class SQLGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "guard_test.db"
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

    def test_accepts_single_select_statement(self):
        sql = "SELECT id, name FROM items ORDER BY id;"

        normalized = validate_readonly_sql(sql)

        self.assertIn("SELECT", normalized)

    def test_accepts_read_only_with_statement(self):
        sql = "WITH sample AS (SELECT 1 AS value) SELECT value FROM sample;"

        normalized = validate_readonly_sql(sql)

        self.assertIn("WITH", normalized)

    def test_rejects_delete_statement(self):
        with self.assertRaisesRegex(SQLGuardError, "只读"):
            validate_readonly_sql("DELETE FROM items")

    def test_rejects_with_delete_statement(self):
        sql = "WITH sample AS (SELECT 1) DELETE FROM items"

        with self.assertRaises(SQLGuardError):
            execute_readonly_query(self.db_path, sql)

    def test_rejects_multiple_statements(self):
        sql = "SELECT * FROM items; DROP TABLE items;"

        with self.assertRaisesRegex(SQLGuardError, "一条"):
            validate_readonly_sql(sql)

    def test_rejects_pragma_statement(self):
        with self.assertRaisesRegex(SQLGuardError, "只读"):
            validate_readonly_sql("PRAGMA table_info(items)")

    def test_caps_returned_rows_and_marks_truncation(self):
        result = execute_readonly_query(
            self.db_path,
            "SELECT id, name FROM items ORDER BY id",
            max_rows=2,
        )

        self.assertEqual(result["columns"], ["id", "name"])
        self.assertEqual(result["rows"], [(1, "alpha"), (2, "beta")])
        self.assertTrue(result["truncated"])

    def test_write_attempt_does_not_modify_database(self):
        with self.assertRaises(SQLGuardError):
            execute_readonly_query(self.db_path, "WITH sample AS (SELECT 1) DELETE FROM items")

        connection = sqlite3.connect(self.db_path)
        try:
            row_count = connection.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        finally:
            connection.close()

        self.assertEqual(row_count, 3)

    def test_rejects_system_table_query(self):
        with self.assertRaisesRegex(SQLGuardError, "系统表"):
            validate_readonly_sql("SELECT * FROM sqlite_master")

    def test_accepts_cte_without_false_system_table_denial(self):
        sql = "WITH sample AS (SELECT id FROM items) SELECT id FROM sample"

        normalized = validate_readonly_sql(sql)

        self.assertIn("WITH", normalized)

    def test_auto_limits_query_without_limit(self):
        result = execute_readonly_query(
            self.db_path,
            "SELECT id FROM items ORDER BY id",
            max_rows=2,
        )

        self.assertEqual(result["rows"], [(1,), (2,)])
        self.assertTrue(result["truncated"])

    def test_preserves_existing_limit(self):
        result = execute_readonly_query(
            self.db_path,
            "SELECT id FROM items ORDER BY id LIMIT 1",
            max_rows=100,
        )

        self.assertEqual(result["rows"], [(1,)])
        self.assertFalse(result["truncated"])

    def test_group_by_distinct_succeeds_with_inaccessible_temp_dir(self):
        import os
        from unittest.mock import patch

        with patch.dict(
            os.environ,
            {"TMP": r"Z:\nonexistent_tmp_dir", "TEMP": r"Z:\nonexistent_tmp_dir"},
            clear=False,
        ):
            result = execute_readonly_query(
                self.db_path,
                "SELECT name, COUNT(DISTINCT id) AS cnt FROM items GROUP BY name ORDER BY cnt DESC",
                max_rows=10,
            )

        self.assertEqual(result["row_count"], 3)


if __name__ == "__main__":
    unittest.main()

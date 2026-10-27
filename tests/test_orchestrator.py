import sqlite3
import tempfile
import unittest
from pathlib import Path

from sql_rag.orchestrator import run_text_to_sql
from sql_rag.text_to_sql import TextToSQLParseError


class TextToSQLOrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "orchestrator_test.db"
        connection = sqlite3.connect(self.db_path)
        connection.execute("CREATE TABLE orders (order_id INTEGER PRIMARY KEY, status TEXT)")
        connection.executemany(
            "INSERT INTO orders (status) VALUES (?)",
            [("completed",), ("completed",), ("paid",), ("cancelled",)],
        )
        connection.commit()
        connection.close()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_runs_prompt_parse_and_query_end_to_end(self):
        captured_prompts = []
        schema = "## orders\n- order_id: INTEGER PRIMARY KEY\n- status: TEXT"

        def model(prompt):
            captured_prompts.append(prompt)
            return "SELECT status, COUNT(*) AS order_count FROM orders GROUP BY status ORDER BY status;"

        result = run_text_to_sql(
            "按状态统计订单数",
            schema,
            self.db_path,
            model,
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["columns"], ["status", "order_count"])
        self.assertEqual(
            result["rows"],
            [("cancelled", 1), ("completed", 2), ("paid", 1)],
        )
        self.assertFalse(result["truncated"])
        self.assertEqual(len(captured_prompts), 1)
        self.assertIn("按状态统计订单数", captured_prompts[0])
        self.assertIn(schema, captured_prompts[0])

    def test_returns_unanswerable_without_opening_database(self):
        missing_db = Path(self.temp_dir.name) / "missing.db"

        result = run_text_to_sql(
            "当前库存是多少？",
            "## products",
            missing_db,
            lambda prompt: "UNANSWERABLE: 当前数据库没有库存表",
        )

        self.assertEqual(result["status"], "unanswerable")
        self.assertIsNone(result["sql"])
        self.assertEqual(result["reason"], "当前数据库没有库存表")

    def test_accepts_markdown_fenced_sql_from_model(self):
        response = """```sql
SELECT COUNT(*) AS order_count FROM orders;
```"""

        result = run_text_to_sql(
            "订单总数是多少？",
            "## orders",
            self.db_path,
            lambda prompt: response,
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["rows"], [(4,)])

    def test_rejects_write_sql_before_database_execution(self):
        with self.assertRaises(TextToSQLParseError):
            run_text_to_sql(
                "删除订单",
                "## orders",
                self.db_path,
                lambda prompt: "DELETE FROM orders",
            )

        connection = sqlite3.connect(self.db_path)
        try:
            count = connection.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(count, 4)

    def test_marks_result_as_truncated(self):
        result = run_text_to_sql(
            "列出订单状态",
            "## orders",
            self.db_path,
            lambda prompt: "SELECT status FROM orders ORDER BY order_id",
            max_rows=2,
        )

        self.assertEqual(result["rows"], [("completed",), ("completed",)])
        self.assertTrue(result["truncated"])
        self.assertEqual(result["row_count"], 2)


if __name__ == "__main__":
    unittest.main()

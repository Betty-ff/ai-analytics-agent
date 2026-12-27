import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.sql_rag.orchestrator import run_text_to_sql
from app.sql_rag.text_to_sql import TextToSQLParseError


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

    def test_semantic_verifier_triggers_retry_on_high_risk_sql(self):
        connection = sqlite3.connect(self.db_path)
        connection.execute(
            "CREATE TABLE order_items (item_id INTEGER PRIMARY KEY, order_id INTEGER, item_amount REAL)"
        )
        connection.execute("ALTER TABLE orders ADD COLUMN coupon_amount REAL DEFAULT 0")
        connection.execute("UPDATE orders SET coupon_amount = 10.0 WHERE order_id = 1")
        connection.executemany(
            "INSERT INTO order_items (order_id, item_amount) VALUES (?, ?)",
            [(1, 50.0), (1, 60.0), (2, 40.0)],
        )
        connection.commit()
        connection.close()

        calls = []

        def model(prompt):
            calls.append(prompt)
            if len(calls) == 1:
                return (
                    "SELECT SUM(o.coupon_amount) AS coupon_total "
                    "FROM orders o JOIN order_items oi ON oi.order_id = o.order_id"
                )
            return (
                "WITH oi_agg AS (SELECT order_id, SUM(item_amount) AS amt FROM order_items GROUP BY order_id) "
                "SELECT SUM(o.coupon_amount) AS coupon_total "
                "FROM orders o JOIN oi_agg oi ON oi.order_id = o.order_id"
            )

        result = run_text_to_sql(
            "统计有明细订单的优惠券总额",
            "## orders\n## order_items",
            self.db_path,
            model,
        )

        self.assertEqual(len(calls), 2)
        self.assertTrue(result["semantic_retried"])
        self.assertEqual(result["rows"], [(10.0,)])
        self.assertEqual(result["semantic_warnings"], [])
        self.assertIn("JOIN_FANOUT_SUM", calls[1])

    def test_semantic_verifier_diagnoses_zero_row_enum_mismatch(self):
        result = run_text_to_sql(
            "已完成订单数",
            "## orders\n- status: TEXT",
            self.db_path,
            lambda prompt: "SELECT COUNT(*) AS cnt FROM orders WHERE status = '已完成'",
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["rows"], [(0,)])
        self.assertIn("result_diagnosis", result)
        self.assertIsInstance(result["result_diagnosis"], list)

    def test_semantic_verifier_diagnoses_empty_result_set(self):
        result = run_text_to_sql(
            "列出已完成订单",
            "## orders\n- status: TEXT",
            self.db_path,
            lambda prompt: "SELECT order_id FROM orders WHERE status = '已完成'",
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["rows"], [])
        self.assertTrue(any("0 行" in msg for msg in result["result_diagnosis"]))
        self.assertTrue(any("枚举值" in msg for msg in result["result_diagnosis"]))


if __name__ == "__main__":
    unittest.main()

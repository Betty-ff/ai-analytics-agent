import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from sql_rag.agent_tool import create_sql_query_tool


class SQLQueryAgentToolTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "agent_tool_test.db"
        connection = sqlite3.connect(self.db_path)
        connection.execute("CREATE TABLE orders (order_id INTEGER PRIMARY KEY, status TEXT)")
        connection.executemany(
            "INSERT INTO orders (status) VALUES (?)",
            [("completed",), ("completed",), ("paid",)],
        )
        connection.commit()
        connection.close()
        self.schema = "## orders\n- order_id: INTEGER PRIMARY KEY\n- status: TEXT"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_tool_has_query_name_description_and_question_argument(self):
        tool = create_sql_query_tool(
            self.db_path,
            self.schema,
            lambda prompt: "SELECT 1;",
        )

        self.assertEqual(tool.name, "query_ecommerce_database")
        self.assertIn("数据库", tool.description)
        self.assertEqual(set(tool.args), {"question"})

    def test_returns_structured_json_for_successful_query(self):
        tool = create_sql_query_tool(
            self.db_path,
            self.schema,
            lambda prompt: (
                "SELECT status, COUNT(*) AS order_count "
                "FROM orders GROUP BY status ORDER BY status;"
            ),
        )

        payload = json.loads(tool.invoke({"question": "按状态统计订单数"}))

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["columns"], ["status", "order_count"])
        self.assertEqual(payload["rows"], [["completed", 2], ["paid", 1]])

    def test_returns_structured_json_for_unanswerable_question(self):
        tool = create_sql_query_tool(
            self.db_path,
            self.schema,
            lambda prompt: "UNANSWERABLE: 当前数据库没有库存表",
        )

        payload = json.loads(tool.invoke({"question": "当前库存是多少？"}))

        self.assertEqual(payload["status"], "unanswerable")
        self.assertEqual(payload["reason"], "当前数据库没有库存表")

    def test_returns_structured_error_for_invalid_sql(self):
        tool = create_sql_query_tool(
            self.db_path,
            self.schema,
            lambda prompt: "DELETE FROM orders",
        )

        payload = json.loads(tool.invoke({"question": "删除所有订单"}))

        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error_type"], "parse_error")
        self.assertIn("只读", payload["message"])


if __name__ == "__main__":
    unittest.main()

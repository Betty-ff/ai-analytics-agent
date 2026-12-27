import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.sql_rag.agent_tool import create_sql_query_tool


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
        self.metrics = [
            {
                "id": "total_order_count",
                "priority": 65,
                "name": "全部订单数",
                "description": "统计全部订单",
                "keywords": ["订单数"],
                "sql": "SELECT COUNT(*) AS order_count FROM orders;",
            }
        ]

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
        self.assertIn("不得传 SQL", tool.description)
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

    def test_metric_hit_uses_controlled_sql_without_fallback(self):
        def model(prompt):
            if "指标路由器" in prompt:
                return '{"metric_id": "total_order_count"}'
            raise AssertionError("指标命中时不应调用自由 SQL 生成")

        tool = create_sql_query_tool(
            self.db_path,
            self.schema,
            model,
            metrics=self.metrics,
        )

        payload = json.loads(tool.invoke({"question": "订单数是多少"}))

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["source"], "metric_layer")
        self.assertEqual(payload["metric_id"], "total_order_count")
        self.assertEqual(payload["rows"], [[3]])

    def test_unsupported_metric_uses_text_to_sql_fallback(self):
        prompts = []

        def model(prompt):
            prompts.append(prompt)
            if "指标路由器" in prompt:
                return "UNSUPPORTED"
            return "SELECT status, COUNT(*) AS order_count FROM orders GROUP BY status;"

        tool = create_sql_query_tool(
            self.db_path,
            self.schema,
            model,
            metrics=self.metrics,
        )

        payload = json.loads(tool.invoke({"question": "按状态统计订单"}))

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["source"], "text_to_sql")
        self.assertIsNone(payload["metric_id"])
        self.assertEqual(len(prompts), 2)


if __name__ == "__main__":
    unittest.main()

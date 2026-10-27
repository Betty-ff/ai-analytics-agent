import sqlite3
import tempfile
import unittest
from pathlib import Path

from sql_rag.metric_router import (
    MetricRouterError,
    build_metric_router_prompt,
    parse_metric_router_output,
    route_metric,
    run_metric_question_with_router,
)


class MetricRouterTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "router_test.db"
        connection = sqlite3.connect(self.db_path)
        connection.execute("CREATE TABLE orders (order_id INTEGER PRIMARY KEY, status TEXT)")
        connection.executemany(
            "INSERT INTO orders (status) VALUES (?)",
            [("completed",), ("paid",), ("cancelled",)],
        )
        connection.commit()
        connection.close()
        self.metrics = [
            {
                "id": "total_order_count",
                "name": "全部订单数",
                "description": "统计全部订单",
                "keywords": ["所有订单"],
                "sql": "SELECT COUNT(*) AS order_count FROM orders;",
            },
            {
                "id": "status_counts",
                "name": "各状态订单数",
                "description": "按状态分组统计",
                "keywords": ["按状态"],
                "sql": (
                    "SELECT status, COUNT(*) AS order_count "
                    "FROM orders GROUP BY status ORDER BY status;"
                ),
            },
        ]

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_prompt_contains_question_and_metric_ids(self):
        prompt = build_metric_router_prompt(
            "按状态统计订单数",
            self.metrics,
        )

        self.assertIn("按状态统计订单数", prompt)
        self.assertIn("total_order_count", prompt)
        self.assertIn("status_counts", prompt)

    def test_parses_json_metric_id(self):
        metric_id = parse_metric_router_output(
            '{"metric_id": "status_counts"}',
            self.metrics,
        )

        self.assertEqual(metric_id, "status_counts")

    def test_parses_unsupported(self):
        metric_id = parse_metric_router_output("UNSUPPORTED", self.metrics)

        self.assertIsNone(metric_id)

    def test_rejects_unknown_metric_id(self):
        with self.assertRaisesRegex(MetricRouterError, "未知指标"):
            parse_metric_router_output("drop_table", self.metrics)

    def test_routes_with_injected_model(self):
        prompts = []

        def model(prompt):
            prompts.append(prompt)
            return '{"metric_id": "total_order_count"}'

        metric_id = route_metric(
            "orders 表记录了多少行？",
            self.metrics,
            model,
        )

        self.assertEqual(metric_id, "total_order_count")
        self.assertEqual(len(prompts), 1)

    def test_executes_selected_metric_after_routing(self):
        result = run_metric_question_with_router(
            "按状态统计订单数",
            self.metrics,
            self.db_path,
            lambda prompt: '{"metric_id": "status_counts"}',
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["metric_id"], "status_counts")
        self.assertEqual(
            result["rows"],
            [("cancelled", 1), ("completed", 1), ("paid", 1)],
        )


if __name__ == "__main__":
    unittest.main()

import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.sql_rag.metrics import (
    execute_metric,
    run_metric_question,
    select_metric,
)


class SemanticMetricTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "metrics_test.db"
        connection = sqlite3.connect(self.db_path)
        connection.execute("CREATE TABLE orders (order_id INTEGER PRIMARY KEY, status TEXT)")
        connection.executemany(
            "INSERT INTO orders (status) VALUES (?)",
            [("completed",), ("completed",), ("paid",), ("cancelled",)],
        )
        connection.commit()
        connection.close()
        self.metrics = [
            {
                "id": "total_order_count",
                "name": "全部订单数",
                "keywords": ["多少笔订单", "所有状态", "订单总数"],
                "sql": "SELECT COUNT(*) AS order_count FROM orders;",
            },
            {
                "id": "valid_order_count",
                "name": "有效订单数",
                "keywords": ["有效订单", "completed", "paid"],
                "sql": (
                    "SELECT COUNT(DISTINCT order_id) AS order_count "
                    "FROM orders WHERE status IN ('completed', 'paid');"
                ),
            },
            {
                "id": "status_counts",
                "name": "各状态订单数",
                "keywords": ["按订单状态统计", "各订单状态", "每个状态"],
                "sql": (
                    "SELECT status, COUNT(*) AS order_count "
                    "FROM orders GROUP BY status ORDER BY status;"
                ),
            },
        ]

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_selects_status_group_metric(self):
        metric = select_metric("按订单状态统计订单数", self.metrics)

        self.assertEqual(metric["id"], "status_counts")

    def test_selects_valid_order_metric(self):
        metric = select_metric(
            "状态为 completed 或 paid 的订单一共有多少笔",
            self.metrics,
        )

        self.assertEqual(metric["id"], "valid_order_count")

    def test_returns_none_for_unknown_question(self):
        self.assertIsNone(select_metric("今天天气怎么样", self.metrics))

    def test_metric_priority_beats_longer_generic_keyword_match(self):
        metrics = [
            {
                "id": "generic",
                "priority": 10,
                "keywords": ["状态为 completed 或 paid"],
                "sql": "SELECT 1;",
            },
            {
                "id": "specific",
                "priority": 100,
                "keywords": ["商品销售总件数"],
                "sql": "SELECT 2;",
            },
        ]

        metric = select_metric(
            "状态为 completed 或 paid 的有效订单中，商品销售总件数是多少",
            metrics,
        )

        self.assertEqual(metric["id"], "specific")

    def test_executes_selected_metric_sql(self):
        metric = self.metrics[0]

        result = execute_metric(metric, self.db_path)

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["metric_id"], "total_order_count")
        self.assertEqual(result["rows"], [(4,)])

    def test_unknown_metric_question_returns_unsupported(self):
        result = run_metric_question("今天天气怎么样", self.metrics, self.db_path)

        self.assertEqual(result["status"], "unsupported")
        self.assertIsNone(result["sql"])


if __name__ == "__main__":
    unittest.main()

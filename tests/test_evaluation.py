import sqlite3
import tempfile
import unittest
from pathlib import Path

from sql_rag.evaluation import run_evaluation


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "evaluation_test.db"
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

    def test_marks_correct_rows_as_passed_ignoring_order(self):
        cases = [
            {
                "id": "status-count",
                "question": "按状态统计订单数",
                "expected_rows": [["paid", 1], ["completed", 2]],
            }
        ]

        result = run_evaluation(
            cases,
            self.schema,
            self.db_path,
            lambda prompt: (
                "SELECT status, COUNT(*) AS order_count "
                "FROM orders GROUP BY status ORDER BY status;"
            ),
        )

        self.assertEqual(result["total"], 1)
        self.assertEqual(result["passed"], 1)
        self.assertTrue(result["results"][0]["passed"])

    def test_uses_numeric_tolerance_for_decimal_results(self):
        cases = [
            {
                "id": "decimal",
                "question": "返回测试金额",
                "expected_rows": [[10.001]],
            }
        ]

        result = run_evaluation(
            cases,
            self.schema,
            self.db_path,
            lambda prompt: "SELECT 10.0 AS amount;",
        )

        self.assertTrue(result["results"][0]["passed"])

    def test_marks_unanswerable_result_as_failed(self):
        cases = [
            {
                "id": "inventory",
                "question": "当前库存是多少？",
                "expected_rows": [[0]],
            }
        ]

        result = run_evaluation(
            cases,
            self.schema,
            self.db_path,
            lambda prompt: "UNANSWERABLE: 当前数据库没有库存表",
        )

        self.assertEqual(result["passed"], 0)
        self.assertEqual(result["results"][0]["status"], "unanswerable")
        self.assertFalse(result["results"][0]["passed"])

    def test_uses_injected_query_runner(self):
        cases = [
            {
                "id": "injected",
                "question": "返回 1",
                "expected_rows": [[1]],
            }
        ]
        calls = []

        def runner(question, schema_card, db_path, model_callable):
            calls.append(question)
            return {
                "status": "ok",
                "sql": "SELECT 1;",
                "rows": [(1,)],
                "truncated": False,
            }

        result = run_evaluation(
            cases,
            self.schema,
            self.db_path,
            lambda prompt: "unused",
            query_runner=runner,
        )

        self.assertEqual(calls, ["返回 1"])
        self.assertEqual(result["passed"], 1)

    def test_preserves_selected_tables_from_query_runner(self):
        cases = [
            {
                "id": "selected-tables",
                "question": "订单数",
                "expected_rows": [[1]],
            }
        ]

        result = run_evaluation(
            cases,
            self.schema,
            self.db_path,
            lambda prompt: "unused",
            query_runner=lambda *args: {
                "status": "ok",
                "sql": "SELECT 1;",
                "rows": [(1,)],
                "truncated": False,
                "selected_tables": ["orders"],
            },
        )

        self.assertEqual(result["results"][0]["selected_tables"], ["orders"])

    def test_preserves_metric_identity_from_query_runner(self):
        cases = [
            {
                "id": "metric-identity",
                "question": "订单数",
                "expected_rows": [[1]],
            }
        ]

        result = run_evaluation(
            cases,
            self.schema,
            self.db_path,
            lambda prompt: "unused",
            query_runner=lambda *args: {
                "status": "ok",
                "sql": "SELECT 1;",
                "rows": [(1,)],
                "truncated": False,
                "metric_id": "total_order_count",
                "metric_name": "全部订单数",
            },
        )

        self.assertEqual(
            result["results"][0]["metric_id"],
            "total_order_count",
        )
        self.assertEqual(result["results"][0]["metric_name"], "全部订单数")


if __name__ == "__main__":
    unittest.main()

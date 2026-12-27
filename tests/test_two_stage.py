import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.sql_rag.two_stage import (
    filter_schema_context,
    run_text_to_sql_two_stage,
    select_relevant_tables,
)


class TwoStageTextToSQLTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "two_stage_test.db"
        connection = sqlite3.connect(self.db_path)
        connection.execute("CREATE TABLE orders (order_id INTEGER PRIMARY KEY, status TEXT)")
        connection.executemany(
            "INSERT INTO orders (status) VALUES (?)",
            [("completed",), ("paid",)],
        )
        connection.commit()
        connection.close()
        self.schema = {
            "database": {"rules": ["rule"]},
            "tables": {
                "orders": {"columns": {"order_id": "INTEGER", "status": "TEXT"}},
                "customers": {"columns": {"customer_id": "INTEGER"}},
                "order_items": {"columns": {"item_id": "INTEGER"}},
            },
            "relationships": [
                "orders.customer_id = customers.customer_id",
                "order_items.order_id = orders.order_id",
            ],
            "metrics": {"order_count": "COUNT(DISTINCT orders.order_id)"},
            "few_shot_examples": [
                {"question": "订单数", "sql": "SELECT COUNT(*) FROM orders;"},
                {"question": "客户数", "sql": "SELECT COUNT(*) FROM customers;"},
            ],
        }

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_parses_json_table_selection(self):
        selected = select_relevant_tables(
            "订单和商品明细各有多少？",
            self.schema,
            lambda prompt: '["orders", "order_items"]',
        )

        self.assertEqual(selected, ["orders", "order_items"])

    def test_falls_back_to_all_tables_when_selection_is_invalid(self):
        selected = select_relevant_tables(
            "未知问题",
            self.schema,
            lambda prompt: "我不知道应该选择哪些表",
        )

        self.assertEqual(selected, ["orders", "customers", "order_items"])

    def test_filters_tables_relationships_and_examples(self):
        filtered = filter_schema_context(self.schema, ["orders"])

        self.assertEqual(list(filtered["tables"]), ["orders"])
        self.assertEqual(filtered["relationships"], [])
        self.assertEqual(
            [example["question"] for example in filtered["few_shot_examples"]],
            ["订单数"],
        )
        self.assertIn("metrics", filtered)

    def test_runs_table_selection_then_sql_generation(self):
        prompts = []

        def model(prompt):
            prompts.append(prompt)
            if "候选表名" in prompt:
                return '["orders"]'
            return "SELECT COUNT(*) AS order_count FROM orders;"

        result = run_text_to_sql_two_stage(
            "orders 表有多少订单？",
            self.schema,
            self.db_path,
            model,
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["selected_tables"], ["orders"])
        self.assertEqual(result["rows"], [(2,)])
        self.assertEqual(len(prompts), 2)
        self.assertIn("orders", prompts[0])
        self.assertIn("order_count", prompts[1])


if __name__ == "__main__":
    unittest.main()

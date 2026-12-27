import unittest

from app.sql_rag.text_to_sql import (
    TextToSQLParseError,
    parse_sql_candidate,
)


class TextToSQLOutputTests(unittest.TestCase):
    def test_accepts_plain_select_statement(self):
        result = parse_sql_candidate("SELECT order_id FROM orders LIMIT 5;")

        self.assertEqual(result.status, "sql")
        self.assertEqual(result.sql, "SELECT order_id FROM orders LIMIT 5;")
        self.assertIsNone(result.reason)

    def test_accepts_read_only_with_statement(self):
        result = parse_sql_candidate(
            "WITH sample AS (SELECT 1 AS value) SELECT value FROM sample;"
        )

        self.assertEqual(result.status, "sql")
        self.assertTrue(result.sql.startswith("WITH sample"))

    def test_strips_a_complete_markdown_sql_fence(self):
        output = """```sql
SELECT status, COUNT(*) AS order_count
FROM orders
GROUP BY status;
```"""

        result = parse_sql_candidate(output)

        self.assertEqual(result.status, "sql")
        self.assertTrue(result.sql.startswith("SELECT status"))
        self.assertNotIn("```", result.sql)

    def test_returns_unanswerable_reason(self):
        result = parse_sql_candidate("UNANSWERABLE: 当前数据库没有库存表")

        self.assertEqual(result.status, "unanswerable")
        self.assertIsNone(result.sql)
        self.assertEqual(result.reason, "当前数据库没有库存表")

    def test_rejects_explanation_before_sql(self):
        output = """下面是查询：
SELECT * FROM orders;"""

        with self.assertRaisesRegex(TextToSQLParseError, "只读"):
            parse_sql_candidate(output)

    def test_rejects_multiple_statements(self):
        with self.assertRaisesRegex(TextToSQLParseError, "一条"):
            parse_sql_candidate("SELECT * FROM orders; DROP TABLE orders;")

    def test_rejects_empty_output(self):
        with self.assertRaisesRegex(TextToSQLParseError, "不能为空"):
            parse_sql_candidate("   ")

    def test_rejects_unanswerable_without_reason(self):
        with self.assertRaisesRegex(TextToSQLParseError, "原因"):
            parse_sql_candidate("UNANSWERABLE:")


if __name__ == "__main__":
    unittest.main()

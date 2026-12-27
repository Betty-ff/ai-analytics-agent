import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.sql_rag.metric_router import (
    MetricRouterError,
    _has_rank_dimension_signal,
    _has_specific_dimension_value,
    _is_rank_metric,
    _parse_rank_n,
    build_metric_router_prompt,
    parse_metric_router_output,
    route_metric,
    route_metric_with_fallback,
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

    def test_unsupported_llm_falls_back_to_keyword_match(self):
        result = run_metric_question_with_router(
            "按状态统计订单数",
            self.metrics,
            self.db_path,
            lambda prompt: "UNSUPPORTED",
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["metric_id"], "status_counts")
        self.assertEqual(result["route_source"], "keyword")

    def test_extra_filter_question_skips_keyword_fallback(self):
        metrics = [
            {
                "id": "total_order_count",
                "name": "全部订单数",
                "description": "统计全部订单",
                "keywords": ["订单数"],
                "sql": "SELECT COUNT(*) AS order_count FROM orders;",
            }
        ]
        result = run_metric_question_with_router(
            "2020 年的订单数是多少",
            metrics,
            self.db_path,
            lambda prompt: "UNSUPPORTED",
        )

        self.assertEqual(result["status"], "unsupported")
        self.assertIsNone(result["sql"])

    def test_unsupported_and_no_keyword_returns_unsupported(self):
        result = run_metric_question_with_router(
            "今天天气怎么样",
            self.metrics,
            self.db_path,
            lambda prompt: "UNSUPPORTED",
        )

        self.assertEqual(result["status"], "unsupported")

    def test_rank_dimension_signal_detection(self):
        self.assertTrue(_has_rank_dimension_signal("销售额最高的品类"))
        self.assertTrue(_has_rank_dimension_signal("客单价最高的地区"))
        self.assertTrue(_has_rank_dimension_signal("哪个品类退货率最高"))
        self.assertTrue(_has_rank_dimension_signal("销量排名第一的商品"))
        self.assertFalse(_has_rank_dimension_signal("客单价是多少"))
        self.assertFalse(_has_rank_dimension_signal("各地区的销售分布如何"))

    def test_is_rank_metric_detects_limit_sql(self):
        rank_metrics = [
            {
                "id": "top_sales_category",
                "name": "销售额最高品类",
                "description": "top1",
                "keywords": ["最高品类"],
                "sql": "SELECT category, SUM(total_amount) AS total FROM sales "
                "GROUP BY category ORDER BY total DESC LIMIT 1;",
            },
            {
                "id": "total_sales",
                "name": "全部销售额",
                "description": "全局",
                "keywords": ["销售额"],
                "sql": "SELECT SUM(total_amount) AS total FROM sales;",
            },
        ]
        self.assertTrue(_is_rank_metric(rank_metrics, "top_sales_category"))
        self.assertFalse(_is_rank_metric(rank_metrics, "total_sales"))

    def test_rank_dimension_question_defers_to_text_to_sql(self):
        # LLM 把排名+维度题误路由到全局标量指标 → 应下放 text_to_sql
        metric_id, source = route_metric_with_fallback(
            "客单价最高的地区",
            self.metrics,
            lambda prompt: '{"metric_id": "total_order_count"}',
        )

        self.assertIsNone(metric_id)
        self.assertIsNone(source)

    def test_rank_dimension_llm_topn_metric_is_accepted(self):
        rank_metrics = [
            {
                "id": "top_sales_category",
                "name": "销售额最高品类",
                "description": "top1",
                "keywords": ["最高品类"],
                "sql": "SELECT category, SUM(total_amount) AS total FROM sales "
                "GROUP BY category ORDER BY total DESC LIMIT 1;",
            }
        ]
        metric_id, source = route_metric_with_fallback(
            "销售额最高的品类",
            rank_metrics,
            lambda prompt: '{"metric_id": "top_sales_category"}',
        )

        self.assertEqual(metric_id, "top_sales_category")
        self.assertEqual(source, "llm")

    def test_rank_dimension_skips_keyword_fallback(self):
        # LLM UNSUPPORTED + 排名维度信号 → 不做关键词兜底，下放 text_to_sql
        metric_id, source = route_metric_with_fallback(
            "销售额最高的品类",
            self.metrics,
            lambda prompt: "UNSUPPORTED",
        )

        self.assertIsNone(metric_id)
        self.assertIsNone(source)

    def test_parse_rank_n(self):
        self.assertEqual(_parse_rank_n("销量 top10 的商品"), 10)
        self.assertEqual(_parse_rank_n("销量前10名的商品"), 10)
        self.assertEqual(_parse_rank_n("销量前十的商品"), 10)
        self.assertEqual(_parse_rank_n("销量第5名的商品"), 5)
        self.assertIsNone(_parse_rank_n("销量最高的商品"))
        self.assertIsNone(_parse_rank_n("客单价是多少"))

    def test_specific_dimension_value_detection(self):
        self.assertTrue(_has_specific_dimension_value("广州地区销量最高的商品"))
        self.assertTrue(_has_specific_dimension_value("家居品类退货率最高"))
        self.assertFalse(_has_specific_dimension_value("哪个品类退货率最高"))
        self.assertFalse(_has_specific_dimension_value("各城市客户数"))
        self.assertFalse(_has_specific_dimension_value("销售额最高的品类"))
        self.assertFalse(_has_specific_dimension_value("销量最高的商品"))
        # 实体名/度量名不是具体取值（回归：正则误判曾导致 30 题里 10 题被误下放）
        self.assertFalse(_has_specific_dimension_value("按订单状态统计订单数"))
        self.assertFalse(_has_specific_dimension_value("customers 表中一共有多少位客户"))
        self.assertFalse(_has_specific_dimension_value("各获客渠道客户数"))
        self.assertFalse(_has_specific_dimension_value("按商品品类统计商品数量"))

    def test_rank_n_mismatch_defers_to_text_to_sql(self):
        # 「top10」要求 N=10，目录只有 LIMIT 1 的 top-N 指标 → 下放
        rank_metrics = [
            {
                "id": "top_product_by_units",
                "name": "销量最高商品",
                "description": "top1",
                "keywords": ["销量最高商品"],
                "sql": "SELECT product_id, SUM(quantity) AS units FROM sales "
                "GROUP BY product_id ORDER BY units DESC LIMIT 1;",
            }
        ]
        metric_id, source = route_metric_with_fallback(
            "广州地区销量top10的商品",
            rank_metrics,
            lambda prompt: '{"metric_id": "top_product_by_units"}',
        )

        self.assertIsNone(metric_id)
        self.assertIsNone(source)

    def test_specific_dimension_value_defers_to_text_to_sql(self):
        # 「广州」是具体维度取值，LIMIT 1 指标不含城市过滤 → 下放
        rank_metrics = [
            {
                "id": "top_product_by_units",
                "name": "销量最高商品",
                "description": "top1",
                "keywords": ["销量最高商品"],
                "sql": "SELECT product_id, SUM(quantity) AS units FROM sales "
                "GROUP BY product_id ORDER BY units DESC LIMIT 1;",
            }
        ]
        metric_id, source = route_metric_with_fallback(
            "广州地区销量最高的商品",
            rank_metrics,
            lambda prompt: '{"metric_id": "top_product_by_units"}',
        )

        self.assertIsNone(metric_id)
        self.assertIsNone(source)

    def test_open_topn_metric_still_accepted(self):
        # 开放单一名次（无具体取值、无 N>1）仍走 top-N 指标，不回归
        rank_metrics = [
            {
                "id": "top_product_by_units",
                "name": "销量最高商品",
                "description": "top1",
                "keywords": ["销量最高商品"],
                "sql": "SELECT product_id, SUM(quantity) AS units FROM sales "
                "GROUP BY product_id ORDER BY units DESC LIMIT 1;",
            }
        ]
        metric_id, source = route_metric_with_fallback(
            "销量最高的商品",
            rank_metrics,
            lambda prompt: '{"metric_id": "top_product_by_units"}',
        )

        self.assertEqual(metric_id, "top_product_by_units")
        self.assertEqual(source, "llm")


if __name__ == "__main__":
    unittest.main()

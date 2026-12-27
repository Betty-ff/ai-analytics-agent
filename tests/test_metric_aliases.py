import unittest

from app.sql_rag.metric_aliases import (
    is_metric_definition_question,
    select_metric_alias,
)


class MetricAliasTests(unittest.TestCase):
    def setUp(self):
        self.aliases = [
            {
                "id": "valid_order_count",
                "name": "有效订单数",
                "aliases": ["有效订单数", "有效订单", "去重订单数"],
                "knowledge_query": "有效订单数 定义 completed paid",
                "priority": 100,
            },
            {
                "id": "average_order_value",
                "name": "客单价",
                "aliases": ["客单价", "平均订单金额", "AOV"],
                "knowledge_query": "客单价 AOV 公式 GMV 有效订单数",
                "priority": 100,
            },
            {
                "id": "refund_total",
                "name": "退款金额合计",
                "aliases": ["退款总额", "退款金额合计", "退款总额口径"],
                "knowledge_query": "退款金额 定义 returns.refund_amount",
                "priority": 100,
            },
            {
                "id": "order_channel_counts",
                "name": "各订单渠道订单数",
                "aliases": ["渠道订单数", "订单渠道订单数", "订单渠道"],
                "knowledge_query": "订单渠道 orders.channel 定义",
                "priority": 90,
            },
        ]

    def test_selects_metric_alias_from_definition_question(self):
        metric = select_metric_alias(
            "有效订单数的状态过滤条件是什么？",
            self.aliases,
        )

        self.assertEqual(metric["id"], "valid_order_count")

    def test_selects_aov_alias(self):
        metric = select_metric_alias("客单价怎么算？", self.aliases)

        self.assertEqual(metric["id"], "average_order_value")

    def test_selects_refund_total_alias(self):
        metric = select_metric_alias(
            "退款总额的指标口径是什么？",
            self.aliases,
        )

        self.assertEqual(metric["id"], "refund_total")

    def test_selects_order_channel_alias(self):
        metric = select_metric_alias(
            "各渠道订单数按哪个字段分组？",
            self.aliases,
        )

        self.assertEqual(metric["id"], "order_channel_counts")

    def test_detects_metric_definition_question_phrases(self):
        questions = [
            "有效订单数的状态过滤条件是什么？",
            "客单价怎么算？",
            "退款总额的指标口径是什么？",
            "各渠道订单数按哪个字段分组？",
        ]

        for question in questions:
            with self.subTest(question=question):
                self.assertTrue(is_metric_definition_question(question))

    def test_does_not_treat_result_query_as_definition_question(self):
        self.assertFalse(
            is_metric_definition_question("客单价是多少？")
        )

    def test_returns_none_for_ambiguous_alias_scores(self):
        aliases = [
            {
                "id": "metric_a",
                "name": "指标 A",
                "aliases": ["同名指标"],
                "priority": 100,
            },
            {
                "id": "metric_b",
                "name": "指标 B",
                "aliases": ["同名指标"],
                "priority": 100,
            },
        ]

        self.assertIsNone(select_metric_alias("同名指标是什么", aliases))


if __name__ == "__main__":
    unittest.main()

import unittest

from app.sql_rag.knowledge_base import SearchResult
from app.sql_rag.section_retrieval import rerank_with_section_rules


class SectionRetrievalTests(unittest.TestCase):
    def test_rule_promotes_gmv_section_over_orders_risk(self):
        results = [
            SearchResult(
                source="schema_card",
                section="5.3 orders / 风险和限制",
                text="订单级优惠券会重复。",
                score=0.75,
                score_components={"base_similarity": 1.0},
            ),
            SearchResult(
                source="metric_dictionary",
                section="1. 收入指标 / GMV",
                text="GMV 已扣明细折扣，未扣订单级优惠券和退款。",
                score=0.30,
                score_components={"base_similarity": 0.4},
            ),
        ]

        reranked = rerank_with_section_rules(
            "平台成交规模里，明细折扣是否已扣？优惠券和退款呢？",
            results,
        )

        self.assertEqual(reranked[0].source, "metric_dictionary")
        self.assertEqual(reranked[0].section, "1. 收入指标 / GMV")
        self.assertGreater(
            reranked[0].score_components["section_metadata_boost"],
            0,
        )

    def test_rule_promotes_connection_grain_section(self):
        results = [
            SearchResult(
                source="schema_card",
                section="7. 指标口径 / 7.3 客单价",
                text="客单价需要先聚合到订单粒度。",
                score=0.65,
                score_components={"base_similarity": 1.0},
            ),
            SearchResult(
                source="schema_card",
                section="4.3 连接粒度",
                text="连接订单级字段前，应先把 order_items 聚合到订单粒度。",
                score=0.20,
                score_components={"base_similarity": 0.2},
            ),
        ]

        reranked = rerank_with_section_rules(
            "订单级字段连接商品明细前，为什么先聚合到订单粒度？",
            results,
        )

        self.assertEqual(reranked[0].section, "4.3 连接粒度")

    def test_unmatched_query_preserves_original_order(self):
        results = [
            SearchResult(
                source="metric_dictionary",
                section="1. 收入指标 / GMV",
                text="GMV 定义。",
                score=0.8,
                score_components={"base_similarity": 1.0},
            ),
            SearchResult(
                source="metric_dictionary",
                section="1. 收入指标 / 净收入",
                text="净收入定义。",
                score=0.4,
                score_components={"base_similarity": 0.5},
            ),
        ]

        reranked = rerank_with_section_rules("介绍一下这个系统", results)

        self.assertEqual(
            [result.section for result in reranked],
            ["1. 收入指标 / GMV", "1. 收入指标 / 净收入"],
        )

    def test_rule_requires_all_required_terms(self):
        results = [
            SearchResult(
                source="metric_dictionary",
                section="1. 收入指标 / GMV",
                text="GMV 定义。",
                score=0.2,
                score_components={"base_similarity": 0.4},
            ),
            SearchResult(
                source="metric_dictionary",
                section="1. 收入指标 / 净收入",
                text="净收入定义。",
                score=0.3,
                score_components={"base_similarity": 0.5},
            ),
        ]

        reranked = rerank_with_section_rules(
            "GMV 指标是什么意思？",
            results,
        )

        self.assertEqual(reranked[0].section, "1. 收入指标 / 净收入")

    def test_historical_cost_rule_accepts_year_and_cost_field_phrasing(self):
        results = [
            SearchResult(
                source="schema_card",
                section="5.2 products / 字段",
                text="products.cost 表示当前平均成本。",
                score=0.90,
                score_components={"base_similarity": 1.0},
            ),
            SearchResult(
                source="data_limitations",
                section="历史成本",
                text="products.cost 是当前成本，不是成交时成本。",
                score=0.50,
                score_components={"base_similarity": 0.5},
            ),
        ]

        reranked = rerank_with_section_rules(
            "用今年的 products.cost 回算去年成交毛利，数值可靠吗？",
            results,
        )

        self.assertEqual(reranked[0].source, "data_limitations")
        self.assertEqual(reranked[0].section, "历史成本")

    def test_product_price_rule_accepts_plain_unit_price_phrasing(self):
        results = [
            SearchResult(
                source="schema_card",
                section="5.4 order_items / 字段",
                text="order_items.unit_price 表示成交单价。",
                score=0.90,
                score_components={"base_similarity": 1.0},
            ),
            SearchResult(
                source="schema_card",
                section="5.2 products / 风险和限制",
                text="unit_price 是当前标价，不能代替成交价格。",
                score=0.50,
                score_components={"base_similarity": 0.5},
            ),
        ]

        reranked = rerank_with_section_rules(
            "商品表里的 unit_price 能否当作成交单价使用？",
            results,
        )

        self.assertEqual(reranked[0].source, "schema_card")
        self.assertEqual(reranked[0].section, "5.2 products / 风险和限制")

    def test_unique_identifier_alias_promotes_order_items_key_section(self):
        results = [
            SearchResult(
                source="schema_card",
                section="5.5 returns / 键",
                text="returns.return_id 是退货单主键。",
                score=0.90,
                score_components={"base_similarity": 1.0},
            ),
            SearchResult(
                source="schema_card",
                section="5.4 order_items / 风险和限制",
                text="order_id 和 product_id 不是唯一业务键。",
                score=0.60,
                score_components={"base_similarity": 0.6},
            ),
        ]

        reranked = rerank_with_section_rules(
            "订单业务键能否唯一标识 order_items 的一行？",
            results,
        )

        self.assertEqual(reranked[0].section, "5.4 order_items / 风险和限制")


if __name__ == "__main__":
    unittest.main()

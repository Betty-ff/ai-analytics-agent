import unittest
from pathlib import Path

from app.sql_rag.knowledge_base import (
    KnowledgeBase,
    KnowledgeChunk,
    build_knowledge_base,
    split_markdown_document,
)


class KnowledgeBaseTests(unittest.TestCase):
    def setUp(self):
        self.document = """# 指标知识

## GMV

GMV 等于商品数量乘成交单价，再减去明细折扣。
GMV 不扣订单级优惠券、运费和退款。

## 复购率

复购率等于复购客户数除以已购买客户数。
没有订单的客户不进入复购率分母。
"""

    def test_splits_markdown_by_level_two_sections(self):
        chunks = split_markdown_document(self.document, "metric_dictionary")

        self.assertEqual([chunk.section for chunk in chunks], ["GMV", "复购率"])
        self.assertTrue(all(chunk.source == "metric_dictionary" for chunk in chunks))
        self.assertIn("明细折扣", chunks[0].text)

    def test_searches_chinese_metric_definition(self):
        kb = build_knowledge_base({"metric_dictionary": self.document})

        results = kb.search("GMV 的计算口径是什么", top_k=2)

        self.assertGreaterEqual(len(results), 1)
        self.assertEqual(results[0].section, "GMV")
        self.assertEqual(results[0].source, "metric_dictionary")

    def test_searches_another_metric_without_cross_matching(self):
        kb = KnowledgeBase(
            split_markdown_document(self.document, "metric_dictionary")
        )

        results = kb.search("复购率分母", top_k=1)

        self.assertEqual(results[0].section, "复购率")
        self.assertIn("已购买客户数", results[0].text)

    def test_splits_level_three_metrics_with_parent_context(self):
        document = """# 指标

## 收入指标

### GMV

GMV 等于商品成交金额。

### 净收入

净收入等于 GMV 减退款。
"""

        chunks = split_markdown_document(document, "metric_dictionary")

        self.assertEqual(
            [chunk.section for chunk in chunks],
            ["收入指标 / GMV", "收入指标 / 净收入"],
        )

    def test_empty_query_returns_no_results(self):
        kb = build_knowledge_base({"metric_dictionary": self.document})

        self.assertEqual(kb.search("   "), [])

    def test_search_exposes_explainable_rerank_components(self):
        kb = build_knowledge_base({"metric_dictionary": self.document})

        results = kb.search(
            "GMV 的计算口径是什么",
            top_k=1,
            candidate_k=5,
        )

        self.assertEqual(len(results), 1)
        self.assertEqual(
            set(results[0].score_components),
            {
                "base_similarity",
                "title_match",
                "entity_match",
                "source_priority",
                "concept_match",
                "generic_penalty",
                "section_metadata_boost",
            },
        )
        self.assertGreater(results[0].score_components["title_match"], 0)

    def test_search_can_disable_section_metadata_for_experiments(self):
        kb = build_knowledge_base({"metric_dictionary": self.document})

        results = kb.search(
            "GMV 的计算口径是什么",
            top_k=1,
            use_section_rules=False,
        )

        self.assertEqual(len(results), 1)
        self.assertNotIn(
            "section_metadata_boost",
            results[0].score_components,
        )

    def test_section_title_match_outranks_body_only_match(self):
        kb = KnowledgeBase(
            [
                KnowledgeChunk(
                    source="metric_dictionary",
                    section="通用说明",
                    text=(
                        "GMV 计算口径是什么。"
                        "GMV 计算口径是什么。"
                        "GMV 计算口径是什么。"
                    ),
                ),
                KnowledgeChunk(
                    source="metric_dictionary",
                    section="GMV",
                    text="项目采用统一的商品交易额口径。",
                ),
            ]
        )

        results = kb.search("GMV 计算口径是什么", top_k=1)

        self.assertEqual(results[0].section, "GMV")

    def test_data_limitation_question_prioritizes_limitation_source(self):
        kb = KnowledgeBase(
            [
                KnowledgeChunk(
                    source="schema_card",
                    section="6. 建议变更 / 6.3 商品品类历史",
                    text=(
                        "历史品类需要匹配购买日期对应的唯一商品品类版本。"
                        "历史品类需要匹配购买日期对应的唯一商品品类版本。"
                    ),
                ),
                KnowledgeChunk(
                    source="data_limitations",
                    section="历史商品属性",
                    text=(
                        "products.category 是当前属性，"
                        "数据库没有完整商品属性历史。"
                    ),
                ),
            ]
        )

        results = kb.search(
            "复盘从前销售时的品类，现有 category 能代表当时状态吗？",
            top_k=1,
        )

        self.assertEqual(results[0].source, "data_limitations")
        self.assertEqual(results[0].section, "历史商品属性")

    def test_sellable_inventory_question_prioritizes_limitation_source(self):
        kb = KnowledgeBase(
            [
                KnowledgeChunk(
                    source="schema_card",
                    section="5.2 products",
                    text="products 表保存商品当前基本属性。",
                ),
                KnowledgeChunk(
                    source="data_limitations",
                    section="库存数据",
                    text=(
                        "当前数据库没有库存表或实时库存数量，"
                        "不能回答可卖数量问题。"
                    ),
                ),
            ]
        )

        results = kb.search(
            "某个商品今天还剩多少可卖，现有数据库能回答吗？",
            top_k=1,
        )

        self.assertEqual(results[0].source, "data_limitations")
        self.assertEqual(results[0].section, "库存数据")
        self.assertEqual(
            results[0].score_components["source_priority"],
            1.0,
        )

    def test_exact_english_entity_outranks_similar_chinese_text(self):
        kb = KnowledgeBase(
            [
                KnowledgeChunk(
                    source="schema_card",
                    section="4. 全局查询规则 / 4.4 当前属性与历史事实",
                    text=(
                        "当前标价能否当作成交单价使用。"
                        "当前标价能否当作成交单价使用。"
                        "当前标价能否当作成交单价使用。"
                    ),
                ),
                KnowledgeChunk(
                    source="schema_card",
                    section="5.2 products / 风险和限制",
                    text=(
                        "unit_price 是当前标价，"
                        "不能代替成交价格。"
                    ),
                ),
            ]
        )

        results = kb.search(
            "unit_price 能否当作成交单价使用？",
            top_k=1,
        )

        self.assertEqual(results[0].section, "5.2 products / 风险和限制")
        self.assertGreater(
            results[0].score_components["entity_match"],
            0,
        )

    def test_search_deduplicates_the_same_source_and_section(self):
        kb = KnowledgeBase(
            [
                KnowledgeChunk(
                    source="metric_dictionary",
                    section="GMV",
                    text="GMV 扣除明细折扣。",
                ),
                KnowledgeChunk(
                    source="metric_dictionary",
                    section="GMV",
                    text="GMV 不扣订单级优惠券。",
                ),
                KnowledgeChunk(
                    source="metric_dictionary",
                    section="复购率",
                    text="复购率等于复购客户数除以购买客户数。",
                ),
            ]
        )

        results = kb.search("GMV 和复购率口径", top_k=2)

        self.assertEqual(len(results), 2)
        self.assertEqual(
            len({(result.source, result.section) for result in results}),
            2,
        )

    def test_order_coupon_duplication_query_prefers_orders_risk_section(self):
        root = Path(__file__).resolve().parents[1]
        documents = {
            "metric_dictionary": (
                root / "knowledge" / "builtin" / "task01_metric_dictionary.md"
            ).read_text(encoding="utf-8"),
            "analysis_report": (
                root / "knowledge" / "builtin" / "task01_analysis_report.md"
            ).read_text(encoding="utf-8"),
            "schema_card": (
                root / "knowledge" / "builtin" / "schema_card.md"
            ).read_text(encoding="utf-8"),
            "data_limitations": (
                root / "knowledge" / "builtin" / "data_limitations.md"
            ).read_text(encoding="utf-8"),
        }
        kb = build_knowledge_base(documents)

        results = kb.search(
            "订单优惠平摊到每条商品明细后，优惠合计会翻倍吗？",
            top_k=3,
        )

        orders_risk = next(
            (
                result
                for result in results
                if result.source == "schema_card"
                and "orders" in result.section
                and "风险和限制" in result.section
            ),
            None,
        )
        self.assertIsNotNone(orders_risk)
        self.assertGreater(
            orders_risk.score_components["concept_match"],
            0,
        )

    def test_production_search_recovers_products_after_candidate_depth_fix(self):
        root = Path(__file__).resolve().parents[1]
        documents = {
            "metric_dictionary": (
                root / "knowledge" / "builtin" / "task01_metric_dictionary.md"
            ).read_text(encoding="utf-8"),
            "analysis_report": (
                root / "knowledge" / "builtin" / "task01_analysis_report.md"
            ).read_text(encoding="utf-8"),
            "schema_card": (
                root / "knowledge" / "builtin" / "schema_card.md"
            ).read_text(encoding="utf-8"),
            "data_limitations": (
                root / "knowledge" / "builtin" / "data_limitations.md"
            ).read_text(encoding="utf-8"),
        }
        kb = build_knowledge_base(documents)

        results = kb.search(
            (
                "products.unit_price 是当前标价，"
                "能当作 order_items 的历史成交单价吗？"
            ),
            top_k=3,
        )

        self.assertTrue(
            any(
                result.source == "schema_card"
                and "5.2 products" in result.section
                for result in results
            )
        )


if __name__ == "__main__":
    unittest.main()

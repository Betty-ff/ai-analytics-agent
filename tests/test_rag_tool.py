import json
import unittest
from pathlib import Path

from app.sql_rag.knowledge_base import SearchResult, build_knowledge_base
from app.sql_rag.rag_tool import (
    assess_evidence,
    create_knowledge_search_tool,
)


class RAGToolTests(unittest.TestCase):
    def setUp(self):
        document = """# 指标

## GMV

GMV 等于商品数量乘成交单价，再减明细折扣。

## 复购率

复购率等于复购客户数除以已购买客户数。
"""
        self.knowledge_base = build_knowledge_base(
            {"metric_dictionary": document}
        )

    def test_tool_has_expected_name_and_question_argument(self):
        tool = create_knowledge_search_tool(self.knowledge_base)

        self.assertEqual(tool.name, "search_metric_knowledge")
        self.assertEqual(set(tool.args), {"question"})
        self.assertIn("来源", tool.description)

    def test_returns_results_with_source_and_section(self):
        tool = create_knowledge_search_tool(self.knowledge_base)

        payload = json.loads(tool.invoke({"question": "GMV 怎么算"}))

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["results"][0]["source"], "metric_dictionary")
        self.assertIn("GMV", payload["results"][0]["section"])
        self.assertIn("明细折扣", payload["results"][0]["text"])

    def test_returns_no_results_status_for_unmatched_query(self):
        tool = create_knowledge_search_tool(self.knowledge_base)

        payload = json.loads(
            tool.invoke({"question": "完全不存在的业务概念 xyzabc"})
        )

        self.assertEqual(payload["status"], "no_results")
        self.assertEqual(payload["results"], [])

    def test_assess_evidence_marks_missing_identifier_insufficient(self):
        assessment = assess_evidence(
            "supplier_rating 和 supplier_delay_rate 字段怎么查？",
            [
                SearchResult(
                    source="schema_card",
                    section="2. 数据库位置",
                    text="项目数据库位于本地数据目录。",
                    score=0.8,
                )
            ],
        )

        self.assertEqual(
            assessment["status"],
            "insufficient_knowledge",
        )
        self.assertEqual(
            assessment["missing_identifiers"],
            ["supplier_rating", "supplier_delay_rate"],
        )

    def test_assess_evidence_marks_mid_confidence_as_weak(self):
        assessment = assess_evidence(
            "广告投放 ROI 应该如何计算？",
            [
                SearchResult(
                    source="analysis_report",
                    section="5. 局限性",
                    text="当前数据缺少广告投放成本，无法完整计算 ROI。",
                    score=0.45,
                    score_components={"source_priority": 0.0},
                )
            ],
        )

        self.assertEqual(assessment["status"], "weak_evidence")

    def test_assess_evidence_keeps_low_but_plausible_score_as_weak(self):
        assessment = assess_evidence(
            "有效订单笔数按哪些状态统计？",
            [
                SearchResult(
                    source="metric_dictionary",
                    section="2. 订单与退款指标 / 有效订单数",
                    text=(
                        "有效订单数统计 completed 和 paid，"
                        "并按订单去重。"
                    ),
                    score=0.28,
                    score_components={"source_priority": 0.0},
                )
            ],
        )

        self.assertEqual(assessment["status"], "weak_evidence")

    def test_assess_evidence_accepts_prioritized_metric_context(self):
        assessment = assess_evidence(
            "有效订单笔数按哪些状态统计？",
            [
                SearchResult(
                    source="metric_dictionary",
                    section="2. 订单与退款指标 / 有效订单数",
                    text="有效订单数只统计 completed 和 paid 状态。",
                    score=0.28,
                    score_components={"source_priority": 1.0},
                )
            ],
        )

        self.assertEqual(assessment["status"], "ok")

    def test_assess_evidence_uses_priority_from_any_top_result(self):
        assessment = assess_evidence(
            "有效订单笔数按哪些状态统计？",
            [
                SearchResult(
                    source="schema_card",
                    section="7. 指标口径",
                    text="订单状态需要过滤。",
                    score=0.28,
                    score_components={"source_priority": 0.0},
                ),
                SearchResult(
                    source="metric_dictionary",
                    section="2. 订单与退款指标 / 有效订单数",
                    text="有效订单数只统计 completed 和 paid。",
                    score=0.27,
                    score_components={"source_priority": 1.0},
                ),
            ],
        )

        self.assertEqual(assessment["status"], "ok")

    def test_assess_evidence_treats_sku_as_generic_question_context(self):
        assessment = assess_evidence(
            "同一订单多次出现同款 SKU 时，"
            "order_id 和 product_id 是否唯一？",
            [
                SearchResult(
                    source="schema_card",
                    section="5.4 order_items / 风险和限制",
                    text=(
                        "order_id 和 product_id 不是唯一业务键，"
                        "同一商品可以有多条明细。"
                    ),
                    score=0.75,
                    score_components={"source_priority": 1.0},
                )
            ],
        )

        self.assertEqual(assessment["status"], "ok")
        self.assertNotIn("SKU", assessment["missing_identifiers"])

    def test_tool_result_includes_evidence_assessment(self):
        tool = create_knowledge_search_tool(self.knowledge_base)

        payload = json.loads(tool.invoke({"question": "GMV 怎么算"}))

        self.assertEqual(payload["status"], "ok")
        self.assertIn("reason", payload)
        self.assertIn("evidence", payload)

    def test_product_price_question_keeps_cross_table_evidence(self):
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
        tool = create_knowledge_search_tool(
            build_knowledge_base(documents)
        )

        payload = json.loads(
            tool.invoke(
                {
                    "question": (
                        "products.unit_price 是当前标价，"
                        "能当作 order_items 的历史成交单价吗？"
                    )
                }
            )
        )

        self.assertIn(
            payload["status"],
            {"ok", "weak_evidence"},
        )
        self.assertEqual(
            payload["evidence"]["missing_identifiers"],
            [],
        )
        self.assertTrue(
            any(
                "5.2 products" in result["section"]
                for result in payload["results"]
            )
        )
        self.assertTrue(
            any(
                "order_items" in result["section"]
                for result in payload["results"]
            )
        )


if __name__ == "__main__":
    unittest.main()


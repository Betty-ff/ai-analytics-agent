import unittest

from sql_rag.knowledge_base import (
    KnowledgeBase,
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


if __name__ == "__main__":
    unittest.main()

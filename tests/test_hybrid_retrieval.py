import unittest

from sql_rag.embedding import HashingEmbeddingProvider
from sql_rag.knowledge_base import build_knowledge_base


class HybridRetrievalTests(unittest.TestCase):
    def test_search_combines_exact_embedding_and_metadata(self):
        documents = {
            "metric_dictionary": """# 指标字典

## 1. 收入指标 / GMV

GMV 等于商品数量乘成交单价减明细折扣。
""",
            "data_limitations": """# 数据限制

## 历史成本

products.cost 是当前成本，不是成交时成本。
""",
        }
        knowledge_base = build_knowledge_base(
            documents,
            embedding_provider=HashingEmbeddingProvider(),
            retrieval_strategy="hybrid",
            legacy_section_rules_enabled=False,
        )

        results = knowledge_base.search(
            "GMV 有没有扣明细折扣？",
            top_k=2,
            candidate_k=32,
        )

        self.assertTrue(results)
        components = results[0].score_components
        self.assertIn("exact_match", components)
        self.assertIn("embedding_similarity", components)
        self.assertIn("section_metadata", components)
        self.assertIn("hybrid_score", components)
        expected = round(
            0.45 * components["exact_match"]
            + 0.40 * components["embedding_similarity"]
            + 0.15 * components["section_metadata"],
            6,
        )
        self.assertAlmostEqual(results[0].score, expected, places=5)

    def test_hybrid_search_does_not_apply_legacy_section_boost(self):
        documents = {
            "schema_card": """# Schema

## 5.2 products

products.unit_price 是当前标价，不能代替成交单价。
""",
        }
        knowledge_base = build_knowledge_base(
            documents,
            embedding_provider=HashingEmbeddingProvider(),
            retrieval_strategy="hybrid",
            legacy_section_rules_enabled=False,
        )

        results = knowledge_base.search(
            "products.unit_price 能当成交单价吗？",
            top_k=2,
            candidate_k=32,
        )

        self.assertTrue(results)
        self.assertNotIn(
            "section_metadata_boost",
            results[0].score_components,
        )


if __name__ == "__main__":
    unittest.main()

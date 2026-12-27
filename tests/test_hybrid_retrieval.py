import unittest

from app.sql_rag.embedding import HashingEmbeddingProvider
from app.sql_rag.hybrid_retrieval import HybridRetriever
from app.sql_rag.knowledge_base import KnowledgeChunk, SearchResult, build_knowledge_base


class _DirectionalEmbeddingProvider:
    model = "directional"

    def embed(self, texts):
        vectors = []
        for text in texts:
            if "早先采购价还能复算吗" in text or "成交时成本快照" in text:
                vectors.append([1.0, 0.0])
            else:
                vectors.append([0.0, 1.0])
        return vectors


class _CountingEmbeddingProvider:
    model = "counting-hash"
    provider_name = "test"
    is_fallback = True

    def __init__(self):
        self.calls = 0
        self._delegate = HashingEmbeddingProvider(dimensions=32)

    def embed(self, texts):
        self.calls += 1
        return self._delegate.embed(texts)


class _TargetFirstReranker:
    last_error = ""

    def rerank(self, query, results, *, top_n):
        ranked = sorted(
            results,
            key=lambda result: result.section != "目标章节",
        )
        return ranked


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

    def test_embedding_channel_recovers_a_semantic_candidate(self):
        target = KnowledgeChunk(
            source="data_limitations",
            section="历史成本",
            text="成交时成本快照不存在。",
        )
        distractor = KnowledgeChunk(
            source="analysis_report",
            section="渠道表现",
            text="订单渠道分布。",
        )
        retriever = HybridRetriever(
            [distractor, target],
            [],
            _DirectionalEmbeddingProvider(),
            lambda query, limit: [
                SearchResult(
                    source=distractor.source,
                    section=distractor.section,
                    text=distractor.text,
                    score=0.2,
                )
            ],
        )

        results = retriever.search(
            "早先采购价还能复算吗",
            top_k=1,
            candidate_k=2,
        )

        self.assertEqual(results[0].section, "历史成本")
        self.assertGreater(
            results[0].score_components["embedding_similarity"],
            0.9,
        )

    def test_source_diversity_does_not_starve_top_k(self):
        chunks = [
            KnowledgeChunk(
                source="metric_dictionary",
                section=f"指标 {index}",
                text=f"指标说明 {index}",
            )
            for index in range(4)
        ]

        def exact_search(query, limit):
            return [
                SearchResult(
                    source=chunk.source,
                    section=chunk.section,
                    text=chunk.text,
                    score=float(4 - index),
                )
                for index, chunk in enumerate(chunks)
            ][:limit]

        retriever = HybridRetriever(
            chunks,
            [],
            HashingEmbeddingProvider(dimensions=16),
            exact_search,
            max_per_source=2,
        )

        results = retriever.search("指标说明", top_k=3, candidate_k=4)

        self.assertEqual(len(results), 3)
        self.assertEqual(
            len({result.section for result in results}),
            3,
        )

    def test_knowledge_base_reuses_chunk_embeddings_across_queries(self):
        provider = _CountingEmbeddingProvider()
        knowledge_base = build_knowledge_base(
            {
                "metric_dictionary": (
                    "## GMV\n\nGMV 扣明细折扣。\n"
                    "## 净收入\n\n净收入等于 GMV 减退款。"
                )
            },
            embedding_provider=provider,
            retrieval_strategy="hybrid",
            legacy_section_rules_enabled=False,
        )

        knowledge_base.search("GMV 怎么算？", top_k=2)
        knowledge_base.search("净收入怎么算？", top_k=2)

        self.assertEqual(provider.calls, 3)

    def test_llm_reranker_runs_after_hybrid_scoring(self):
        chunks = [
            KnowledgeChunk("metric_dictionary", "干扰章节", "相关说明。"),
            KnowledgeChunk("metric_dictionary", "目标章节", "目标定义。"),
        ]

        def exact_search(query, limit):
            return [
                SearchResult(
                    source=chunk.source,
                    section=chunk.section,
                    text=chunk.text,
                    score=1.0 if chunk.section == "干扰章节" else 0.2,
                )
                for chunk in chunks
            ][:limit]

        retriever = HybridRetriever(
            chunks,
            [],
            HashingEmbeddingProvider(dimensions=16),
            exact_search,
            reranker=_TargetFirstReranker(),
        )

        results = retriever.search("问题", top_k=2, candidate_k=2)

        self.assertEqual(results[0].section, "目标章节")


if __name__ == "__main__":
    unittest.main()

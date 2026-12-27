import unittest

from app.sql_rag.knowledge_base import SearchResult
from app.sql_rag.llm_reranker import LocalLLMReranker


class LocalLLMRerankerTests(unittest.TestCase):
    def setUp(self):
        self.results = [
            SearchResult("metric_dictionary", "退款金额", "退款汇总。", 0.8),
            SearchResult("metric_dictionary", "净收入", "净收入等于退款后收入。", 0.7),
            SearchResult("schema_card", "returns", "退货字段。", 0.6),
        ]

    def test_applies_valid_llm_ranking(self):
        reranker = LocalLLMReranker(
            lambda prompt: '{"ranking":[2,1]}',
            candidate_limit=3,
            protect_top_n=0,
        )

        reranked = reranker.rerank("退款后收入", self.results, top_n=3)

        self.assertEqual(
            [result.section for result in reranked],
            ["净收入", "退款金额", "returns"],
        )
        self.assertEqual(
            reranked[0].score_components["llm_rerank_rank"],
            1,
        )

    def test_invalid_output_preserves_hybrid_order(self):
        reranker = LocalLLMReranker(
            lambda prompt: "not json",
            candidate_limit=3,
            protect_top_n=0,
        )

        reranked = reranker.rerank("退款后收入", self.results, top_n=3)

        self.assertEqual(reranked, self.results)
        self.assertIn("llm_rerank_error", reranker.last_error)

    def test_ignores_duplicate_and_out_of_range_indices(self):
        reranker = LocalLLMReranker(
            lambda prompt: '{"ranking":[99,3,3,1]}',
            candidate_limit=3,
            protect_top_n=0,
        )

        reranked = reranker.rerank("退款后收入", self.results, top_n=2)

        self.assertEqual(
            [result.section for result in reranked],
            ["returns", "退款金额", "净收入"],
        )

    def test_protects_hybrid_top_candidate(self):
        reranker = LocalLLMReranker(
            lambda prompt: '{"ranking":[2,1]}',
            candidate_limit=3,
            protect_top_n=1,
        )

        reranked = reranker.rerank("退款后收入", self.results, top_n=2)

        self.assertEqual(
            [result.section for result in reranked[:2]],
            ["退款金额", "净收入"],
        )


if __name__ == "__main__":
    unittest.main()

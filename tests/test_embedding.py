import unittest

from app.sql_rag.embedding import (
    EmbeddingRuntimeError,
    HashingEmbeddingProvider,
    preflight_embedding_provider,
)


class _EmptyEmbeddingProvider:
    model = "empty"
    provider_name = "test"

    def embed(self, texts):
        return [[] for _ in texts]


class _InconsistentEmbeddingProvider:
    model = "inconsistent"
    provider_name = "test"

    def embed(self, texts):
        return [[1.0, 0.0], [1.0]]


class EmbeddingRuntimeTests(unittest.TestCase):
    def test_preflight_reports_consistent_local_provider(self):
        report = preflight_embedding_provider(
            HashingEmbeddingProvider(dimensions=32),
            allow_fallback=True,
        )

        self.assertEqual(report["provider"], "hash")
        self.assertEqual(report["model"], "hash-32")
        self.assertEqual(report["dimensions"], 32)
        self.assertFalse(report["is_fallback"] is False)

    def test_preflight_rejects_hash_for_official_evaluation(self):
        with self.assertRaises(EmbeddingRuntimeError):
            preflight_embedding_provider(
                HashingEmbeddingProvider(),
                allow_fallback=False,
            )

    def test_preflight_rejects_empty_vectors(self):
        with self.assertRaises(EmbeddingRuntimeError):
            preflight_embedding_provider(_EmptyEmbeddingProvider())

    def test_preflight_rejects_inconsistent_dimensions(self):
        with self.assertRaises(EmbeddingRuntimeError):
            preflight_embedding_provider(_InconsistentEmbeddingProvider())


if __name__ == "__main__":
    unittest.main()

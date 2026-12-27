"""Hybrid exact, embedding, and structured metadata retrieval."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from .embedding import EmbeddingProvider, cosine_similarity
from .knowledge_base import KnowledgeChunk, SearchResult
from .section_catalog import SectionCatalogEntry, score_section_metadata


EXACT_WEIGHT = 0.45
EMBEDDING_WEIGHT = 0.40
METADATA_WEIGHT = 0.15
DEFAULT_CANDIDATE_K = 32
_ChunkKey = tuple[str, str]


class HybridRetriever:
    """Combine exact matching, local embeddings, and catalog metadata."""

    def __init__(
        self,
        chunks: Sequence[KnowledgeChunk],
        catalog: Sequence[SectionCatalogEntry],
        embedding_provider: EmbeddingProvider,
        exact_search: Callable[[str, int], list[SearchResult]],
        *,
        max_per_source: int = 2,
        reranker=None,
    ):
        self.chunks = list(chunks)
        self.catalog = {
            (entry.source, entry.section): entry for entry in catalog
        }
        self.embedding_provider = embedding_provider
        self.exact_search = exact_search
        self.max_per_source = max_per_source
        self.reranker = reranker
        self._chunk_embeddings: list[list[float]] | None = None
        self._embedding_error = ""
        self.last_embedding_error = ""
        self.last_rerank_error = ""
        self._chunks_by_key = {
            self._key(chunk.source, chunk.section): chunk
            for chunk in self.chunks
        }

    def search(
        self,
        query: str,
        top_k: int = 3,
        candidate_k: int = DEFAULT_CANDIDATE_K,
    ) -> list[SearchResult]:
        if not query.strip() or top_k < 1:
            return []

        candidate_k = max(1, candidate_k)
        self._ensure_chunk_embeddings()
        query_vector = self._embed_query(query)

        exact_candidates = list(self.exact_search(query, candidate_k))
        embedding_candidates = self._embedding_candidates(
            query_vector,
            candidate_k,
        )
        metadata_candidates = self._metadata_candidates(
            query,
            candidate_k,
        )
        if not (
            exact_candidates
            or embedding_candidates
            or metadata_candidates
        ):
            return []

        exact_by_key = {
            self._key(result.source, result.section): result
            for result in exact_candidates
        }
        embedding_by_key = dict(embedding_candidates)
        metadata_by_key = dict(metadata_candidates)
        candidate_keys = list(
            dict.fromkeys(
                [
                    *exact_by_key,
                    *embedding_by_key,
                    *metadata_by_key,
                ]
            )
        )
        reranked: list[SearchResult] = []
        for key in candidate_keys:
            candidate = exact_by_key.get(key)
            chunk = self._chunks_by_key.get(key)
            if candidate is None and chunk is not None:
                candidate = SearchResult(
                    source=chunk.source,
                    section=chunk.section,
                    text=chunk.text,
                    score=0.0,
                )
            if candidate is None:
                continue

            exact_score = (
                _clamp(float(candidate.score))
                if key in exact_by_key
                else 0.0
            )
            embedding_score = embedding_by_key.get(key, 0.0)
            metadata_score = self._metadata_score(
                query,
                key,
                metadata_by_key,
            )
            final_score = (
                EXACT_WEIGHT * exact_score
                + EMBEDDING_WEIGHT * embedding_score
                + METADATA_WEIGHT * metadata_score
            )
            components = dict(candidate.score_components)
            components.update(
                {
                    "exact_match": round(exact_score, 6),
                    "embedding_similarity": round(embedding_score, 6),
                    "section_metadata": round(metadata_score, 6),
                    "hybrid_score": round(final_score, 6),
                    "embedding_model": self.embedding_provider.model,
                    "candidate_channels": [
                        channel
                        for channel, present in (
                            ("exact", key in exact_by_key),
                            ("embedding", key in embedding_by_key),
                            ("metadata", key in metadata_by_key),
                        )
                        if present
                    ],
                }
            )
            if self.last_embedding_error:
                components["embedding_error"] = self.last_embedding_error
            reranked.append(
                SearchResult(
                    source=candidate.source,
                    section=candidate.section,
                    text=candidate.text,
                    score=round(final_score, 6),
                    score_components=components,
                )
            )

        ordered = sorted(
            reranked,
            key=lambda result: (
                result.score,
                result.score_components.get("exact_match", 0.0),
            ),
            reverse=True,
        )
        if self.reranker is not None:
            try:
                ordered = self.reranker.rerank(
                    query,
                    ordered,
                    top_n=max(1, min(top_k, len(ordered))),
                )
                self.last_rerank_error = str(
                    getattr(self.reranker, "last_error", "")
                )
            except Exception as exc:
                self.last_rerank_error = (
                    f"llm_rerank_error:{type(exc).__name__}"
                )

        return _diversify(
            ordered,
            top_k=top_k,
            max_per_source=self.max_per_source,
        )

    def _embed_query(self, query: str) -> list[float]:
        if self._embedding_error:
            return []
        try:
            vectors = self.embedding_provider.embed([query])
            if not vectors or not vectors[0]:
                raise ValueError("查询向量为空")
            return list(vectors[0])
        except Exception as exc:
            self._record_embedding_error(
                f"query_embedding_error:{type(exc).__name__}"
            )
            return []

    def _embedding_candidates(
        self,
        query_vector: Sequence[float],
        candidate_k: int,
    ) -> list[tuple[_ChunkKey, float]]:
        if (
            not query_vector
            or not self._chunk_embeddings
            or self._embedding_error
        ):
            return []

        scored = []
        for chunk, embedding in zip(self.chunks, self._chunk_embeddings):
            similarity = _clamp(
                cosine_similarity(query_vector, embedding)
            )
            if similarity > 0:
                scored.append(
                    (
                        self._key(chunk.source, chunk.section),
                        similarity,
                    )
                )
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:candidate_k]

    def _metadata_candidates(
        self,
        query: str,
        candidate_k: int,
    ) -> list[tuple[_ChunkKey, float]]:
        scored = []
        for key, entry in self.catalog.items():
            if key not in self._chunks_by_key:
                continue
            metadata_score = score_section_metadata(query, entry)
            if metadata_score > 0:
                scored.append((key, metadata_score))
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:candidate_k]

    def _metadata_score(
        self,
        query: str,
        key: _ChunkKey,
        metadata_by_key: dict[_ChunkKey, float],
    ) -> float:
        if key in metadata_by_key:
            return metadata_by_key[key]
        entry = self.catalog.get(key)
        return score_section_metadata(query, entry) if entry else 0.0

    def _ensure_chunk_embeddings(self) -> None:
        if self._chunk_embeddings is not None or self._embedding_error:
            return
        try:
            embeddings = self.embedding_provider.embed(
                [
                    f"{chunk.section}\n{chunk.text}"
                    for chunk in self.chunks
                ]
            )
            self._validate_chunk_embeddings(embeddings)
            self._chunk_embeddings = embeddings
        except Exception as exc:
            self._chunk_embeddings = []
            self._record_embedding_error(
                f"chunk_embedding_error:{type(exc).__name__}"
            )

    def _validate_chunk_embeddings(
        self,
        embeddings: Sequence[Sequence[float]],
    ) -> None:
        if len(embeddings) != len(self.chunks):
            raise ValueError("章节向量数量不一致")
        dimensions = {
            len(vector)
            for vector in embeddings
            if isinstance(vector, list) and vector
        }
        if (
            len(dimensions) != 1
            or sum(1 for vector in embeddings if vector)
            != len(embeddings)
        ):
            raise ValueError("章节向量为空或维度不一致")

    def _record_embedding_error(self, message: str) -> None:
        self._embedding_error = message
        self.last_embedding_error = message

    @staticmethod
    def _key(source: str, section: str) -> _ChunkKey:
        return source, section


def _diversify(
    results: Sequence[SearchResult],
    *,
    top_k: int,
    max_per_source: int,
) -> list[SearchResult]:
    selected: list[SearchResult] = []
    selected_keys: set[_ChunkKey] = set()
    source_counts: dict[str, int] = {}

    for result in results:
        key = (result.source, result.section)
        if key in selected_keys:
            continue
        if source_counts.get(result.source, 0) >= max_per_source:
            continue
        selected.append(result)
        selected_keys.add(key)
        source_counts[result.source] = (
            source_counts.get(result.source, 0) + 1
        )
        if len(selected) >= top_k:
            return selected

    for result in results:
        key = (result.source, result.section)
        if key in selected_keys:
            continue
        selected.append(result)
        selected_keys.add(key)
        if len(selected) >= top_k:
            break
    return selected


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))

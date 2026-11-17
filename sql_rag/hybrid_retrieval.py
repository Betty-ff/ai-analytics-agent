"""Hybrid exact, embedding, and structured metadata retrieval."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from .embedding import EmbeddingProvider, cosine_similarity
from .knowledge_base import KnowledgeChunk, SearchResult
from .section_catalog import SectionCatalogEntry, score_section_metadata


EXACT_WEIGHT = 0.45
EMBEDDING_WEIGHT = 0.40
METADATA_WEIGHT = 0.15
DEFAULT_CANDIDATE_K = 32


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
    ):
        self.chunks = list(chunks)
        self.catalog = {
            (entry.source, entry.section): entry for entry in catalog
        }
        self.embedding_provider = embedding_provider
        self.exact_search = exact_search
        self.max_per_source = max_per_source
        self._chunk_embeddings: list[list[float]] | None = None
        self._embedding_error = ""

    def search(
        self,
        query: str,
        top_k: int = 3,
        candidate_k: int = DEFAULT_CANDIDATE_K,
    ) -> list[SearchResult]:
        if not query.strip() or top_k < 1:
            return []
        candidates = self.exact_search(query, candidate_k)
        if not candidates:
            return []
        self._ensure_chunk_embeddings()
        query_vector: list[float] = []
        if not self._embedding_error:
            try:
                query_vector = self.embedding_provider.embed([query])[0]
            except Exception as exc:
                self._embedding_error = (
                    f"query_embedding_error:{type(exc).__name__}"
                )

        max_exact = max(result.score for result in candidates) or 1.0
        reranked: list[SearchResult] = []
        for candidate in candidates:
            exact_score = float(candidate.score) / max_exact
            embedding_score = self._embedding_score(
                candidate,
                query_vector,
            )
            catalog_entry = self.catalog.get(
                (candidate.source, candidate.section)
            )
            metadata_score = (
                score_section_metadata(query, catalog_entry)
                if catalog_entry
                else 0.0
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
                }
            )
            reranked.append(
                SearchResult(
                    source=candidate.source,
                    section=candidate.section,
                    text=candidate.text,
                    score=round(final_score, 6),
                    score_components=components,
                )
            )

        return _diversify(
            sorted(
                reranked,
                key=lambda result: (
                    result.score,
                    result.score_components.get("exact_match", 0.0),
                ),
                reverse=True,
            ),
            top_k=top_k,
            max_per_source=self.max_per_source,
        )

    def _ensure_chunk_embeddings(self) -> None:
        if self._chunk_embeddings is not None or self._embedding_error:
            return
        try:
            self._chunk_embeddings = self.embedding_provider.embed(
                [
                    f"{chunk.section}\n{chunk.text}"
                    for chunk in self.chunks
                ]
            )
        except Exception as exc:
            self._chunk_embeddings = []
            self._embedding_error = (
                f"chunk_embedding_error:{type(exc).__name__}"
            )

    def _embedding_score(
        self,
        result: SearchResult,
        query_vector: Sequence[float],
    ) -> float:
        if (
            not query_vector
            or not self._chunk_embeddings
            or self._embedding_error
        ):
            return 0.0
        for chunk, embedding in zip(self.chunks, self._chunk_embeddings):
            if (
                chunk.source == result.source
                and chunk.section == result.section
            ):
                return max(
                    0.0,
                    min(1.0, cosine_similarity(query_vector, embedding)),
                )
        return 0.0


def _diversify(
    results: Sequence[SearchResult],
    *,
    top_k: int,
    max_per_source: int,
) -> list[SearchResult]:
    selected: list[SearchResult] = []
    source_counts: dict[str, int] = {}
    seen_sections: set[tuple[str, str]] = set()
    for result in results:
        key = (result.source, result.section)
        if key in seen_sections:
            continue
        if source_counts.get(result.source, 0) >= max_per_source:
            continue
        selected.append(result)
        seen_sections.add(key)
        source_counts[result.source] = (
            source_counts.get(result.source, 0) + 1
        )
        if len(selected) >= top_k:
            break
    return selected

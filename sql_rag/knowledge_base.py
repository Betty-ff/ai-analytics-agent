"""Small Chinese-friendly TF-IDF knowledge base for RAG."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity


_IDENTIFIER_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")
_TEXT_TOKEN_PATTERN = re.compile(r"[0-9a-z\u4e00-\u9fff]+")
_DATA_LIMIT_MARKERS = (
    "历史",
    "从前",
    "过去",
    "当年",
    "当时",
    "合成",
    "模拟",
    "仿真",
    "仿造",
    "库存",
    "快照",
    "当前属性",
    "当前成本",
    "当前城市",
    "真实经营",
    "真实企业",
    "管理层",
    "可售",
    "可卖",
    "缺货",
    "安全库存",
    "还原",
)
_SCHEMA_MARKERS = (
    "唯一",
    "业务键",
    "主键",
    "粒度",
    "多候选",
    "重复",
    "翻倍",
    "放大",
    "连接",
    "明细",
    "字段",
    "order_id",
    "product_id",
    "item_id",
    "unit_price",
    "标价",
    "目录价",
    "成交价格",
    "成交单价",
    "实付",
    "优惠券",
    "订单优惠",
    "优惠金额",
)
_METRIC_MARKERS = (
    "定义",
    "口径",
    "公式",
    "怎么算",
    "如何算",
    "分子",
    "分母",
    "指标",
    "含义",
    "是什么意思",
)
_GENERIC_SECTION_MARKERS = (
    "通用说明",
    "全局查询规则",
    "指标使用规则",
    "Text-to-SQL 回答要求",
    "建议变更",
)
_DEFAULT_CANDIDATE_DEPTH = 24
_SCORE_WEIGHTS = {
    "base_similarity": 0.35,
    "title_match": 0.25,
    "entity_match": 0.10,
    "source_priority": 0.30,
    "concept_match": 0.20,
    "generic_penalty": 0.20,
}
_ORDER_COUPON_SCOPE_MARKERS = (
    "订单优惠",
    "订单级优惠券",
    "整单优惠",
    "优惠金额",
    "coupon",
)
_ORDER_COUPON_DUPLICATION_MARKERS = (
    "平摊",
    "摊到",
    "复制",
    "合计",
    "翻倍",
    "放大",
    "重复",
    "每条",
    "明细",
)


@dataclass(frozen=True)
class KnowledgeChunk:
    source: str
    section: str
    text: str


@dataclass(frozen=True)
class SearchResult:
    source: str
    section: str
    text: str
    score: float
    score_components: Mapping[str, Any] = field(default_factory=dict)


def split_markdown_document(
    text: str,
    source: str,
    *,
    max_chars: int = 1200,
) -> list[KnowledgeChunk]:
    """Split Markdown by level-two headings and cap chunk length."""
    if not isinstance(text, str) or not text.strip():
        return []

    sections: list[tuple[str, list[str]]] = []
    current_section = "正文"
    current_lines: list[str] = []
    parent_section = ""

    for line in text.splitlines():
        heading = re.match(r"^(##|###)\s+(.+?)\s*$", line)
        if heading:
            if current_lines and _has_body_text(current_lines):
                sections.append((current_section, current_lines))
            level = heading.group(1)
            title = heading.group(2).strip()
            if level == "##":
                parent_section = title
                current_section = title
            else:
                current_section = (
                    f"{parent_section} / {title}"
                    if parent_section
                    else title
                )
            current_lines = [line]
        else:
            current_lines.append(line)

    if current_lines:
        if _has_body_text(current_lines):
            sections.append((current_section, current_lines))

    chunks: list[KnowledgeChunk] = []
    for section, lines in sections:
        section_text = "\n".join(lines).strip()
        if not section_text:
            continue
        for part in _split_long_text(section_text, max_chars):
            chunks.append(
                KnowledgeChunk(
                    source=source,
                    section=section,
                    text=part,
                )
            )
    return chunks


def build_knowledge_base(
    documents: Mapping[str, str],
    *,
    embedding_provider=None,
    retrieval_strategy: str = "tfidf",
    legacy_section_rules_enabled: bool = True,
    reranker=None,
) -> "KnowledgeBase":
    """Build a knowledge base from source-name to document text."""
    chunks: list[KnowledgeChunk] = []
    for source, text in documents.items():
        chunks.extend(split_markdown_document(text, source))
    from .section_catalog import build_section_catalog

    catalog = build_section_catalog(documents, chunks=chunks)
    return KnowledgeBase(
        chunks,
        catalog=catalog,
        embedding_provider=embedding_provider,
        retrieval_strategy=retrieval_strategy,
        legacy_section_rules_enabled=legacy_section_rules_enabled,
        reranker=reranker,
    )


class KnowledgeBase:
    """In-memory TF-IDF vector index with source citations."""

    def __init__(
        self,
        chunks: Sequence[KnowledgeChunk],
        *,
        catalog: Sequence[Any] | None = None,
        embedding_provider=None,
        retrieval_strategy: str = "tfidf",
        legacy_section_rules_enabled: bool = True,
        reranker=None,
    ):
        self.chunks = [
            chunk for chunk in chunks if chunk.text.strip()
        ]
        if catalog is None:
            from .section_catalog import build_section_catalog

            catalog = build_section_catalog({}, chunks=self.chunks)
        self.catalog = list(catalog)
        self.embedding_provider = embedding_provider
        self.retrieval_strategy = retrieval_strategy
        self.legacy_section_rules_enabled = legacy_section_rules_enabled
        self.reranker = reranker
        self._vectorizer: TfidfVectorizer | None = None
        self._matrix = None
        self._hybrid_retriever = None
        if self.chunks:
            self._vectorizer = TfidfVectorizer(
                analyzer="char",
                ngram_range=(2, 4),
                lowercase=True,
            )
            corpus = [
                f"{chunk.section}\n{chunk.text}"
                for chunk in self.chunks
            ]
            self._matrix = self._vectorizer.fit_transform(corpus)

    def search(
        self,
        query: str,
        top_k: int = 3,
        *,
        candidate_k: int | None = None,
        use_section_rules: bool | None = None,
        strategy: str | None = None,
    ) -> list[SearchResult]:
        """Return reranked chunks with source citations."""
        if (
            self._vectorizer is None
            or self._matrix is None
            or not isinstance(query, str)
            or not query.strip()
            or top_k < 1
        ):
            return []

        active_strategy = strategy or self.retrieval_strategy
        active_legacy_rules = (
            self.legacy_section_rules_enabled
            if use_section_rules is None
            else use_section_rules
        )
        if (
            active_strategy == "hybrid"
            and self.embedding_provider is not None
        ):
            from .hybrid_retrieval import HybridRetriever

            if self._hybrid_retriever is None:
                self._hybrid_retriever = HybridRetriever(
                    self.chunks,
                    self.catalog,
                    self.embedding_provider,
                    lambda text, limit: self._base_search(text, limit),
                    reranker=self.reranker,
                )
            results = self._hybrid_retriever.search(
                query,
                top_k=(
                    max(top_k, 32)
                    if active_legacy_rules
                    else top_k
                ),
                candidate_k=(
                    candidate_k
                    if candidate_k and candidate_k > 0
                    else _DEFAULT_CANDIDATE_DEPTH
                ),
            )
            if active_legacy_rules:
                from .section_retrieval import rerank_with_section_rules

                return rerank_with_section_rules(
                    query,
                    results,
                    top_k=top_k,
                )
            return results

        results = self._base_search(
            query,
            (
                candidate_k
                if candidate_k and candidate_k > 0
                else max(_DEFAULT_CANDIDATE_DEPTH, top_k * 4)
            ),
        )
        if active_legacy_rules:
            from .section_retrieval import rerank_with_section_rules

            return rerank_with_section_rules(
                query,
                results,
                top_k=top_k,
            )
        return results[:top_k]

    def _base_search(
        self,
        query: str,
        candidate_k: int,
    ) -> list[SearchResult]:
        """Search the TF-IDF index without applying legacy section rules."""
        if (
            self._vectorizer is None
            or self._matrix is None
            or not isinstance(query, str)
            or not query.strip()
        ):
            return []
        query_vector = self._vectorizer.transform([query])
        scores = cosine_similarity(query_vector, self._matrix).ravel()
        indices = scores.argsort()[::-1]
        candidate_limit = max(1, candidate_k)
        candidate_indices = [
            int(index)
            for index in indices[:candidate_limit]
            if float(scores[index]) > 0
        ]
        if not candidate_indices:
            return []

        max_base_score = max(
            float(scores[index]) for index in candidate_indices
        )
        ranked: list[SearchResult] = []
        for index in candidate_indices:
            chunk = self.chunks[index]
            components = {
                "base_similarity": round(
                    float(scores[index]) / max_base_score,
                    6,
                ),
                "title_match": round(
                    _title_match_score(query, chunk.section),
                    6,
                ),
                "entity_match": round(
                    _entity_match_score(query, chunk.text),
                    6,
                ),
                "source_priority": round(
                    _source_priority(query, chunk.source),
                    6,
                ),
                "concept_match": round(
                    _concept_match_score(query, chunk),
                    6,
                ),
                "generic_penalty": round(
                    _generic_section_penalty(chunk.section),
                    6,
                ),
            }
            final_score = sum(
                components[name] * weight
                for name, weight in _SCORE_WEIGHTS.items()
                if name != "generic_penalty"
            ) - (
                components["generic_penalty"]
                * _SCORE_WEIGHTS["generic_penalty"]
            )
            ranked.append(
                SearchResult(
                    source=chunk.source,
                    section=chunk.section,
                    text=chunk.text,
                    score=round(final_score, 6),
                    score_components=components,
                )
            )

        ranked.sort(
            key=lambda result: (
                result.score,
                result.score_components["base_similarity"],
            ),
            reverse=True,
        )
        results: list[SearchResult] = []
        seen_sections: set[tuple[str, str]] = set()
        for result in ranked:
            section_key = (result.source, result.section)
            if section_key in seen_sections:
                continue
            seen_sections.add(section_key)
            results.append(result)
        return results


def _title_match_score(query: str, section: str) -> float:
    query_terms = _text_features(query)
    section_terms = _text_features(section)
    if not query_terms or not section_terms:
        return 0.0
    overlap = query_terms & section_terms
    return len(overlap) / min(len(query_terms), len(section_terms))


def _entity_match_score(query: str, text: str) -> float:
    identifiers = {
        match.group(0).casefold()
        for match in _IDENTIFIER_PATTERN.finditer(query or "")
        if len(match.group(0)) >= 2
    }
    if not identifiers:
        return 0.0
    folded_text = (text or "").casefold()
    matched = sum(
        1 for identifier in identifiers if identifier in folded_text
    )
    return matched / len(identifiers)


def _source_priority(query: str, source: str) -> float:
    intent = _retrieval_intent(query)
    priorities = {
        "data_limitation": {
            "data_limitations": 1.0,
            "analysis_report": 0.35,
            "schema_card": 0.15,
        },
        "schema_constraint": {
            "schema_card": 1.0,
            "data_limitations": 0.35,
            "metric_dictionary": 0.10,
        },
        "metric_definition": {
            "metric_dictionary": 1.0,
            "schema_card": 0.20,
        },
    }
    return priorities.get(intent, {}).get(source, 0.0)


def _retrieval_intent(query: str) -> str:
    folded = (query or "").casefold()
    if any(marker.casefold() in folded for marker in _DATA_LIMIT_MARKERS):
        return "data_limitation"
    if any(marker.casefold() in folded for marker in _SCHEMA_MARKERS):
        return "schema_constraint"
    if any(marker.casefold() in folded for marker in _METRIC_MARKERS):
        return "metric_definition"
    return "none"


def _concept_match_score(query: str, chunk: KnowledgeChunk) -> float:
    folded_query = (query or "").casefold()
    folded_evidence = f"{chunk.section}\n{chunk.text}".casefold()
    has_order_coupon_scope = any(
        marker.casefold() in folded_query
        for marker in _ORDER_COUPON_SCOPE_MARKERS
    )
    has_duplication_relation = any(
        marker.casefold() in folded_query
        for marker in _ORDER_COUPON_DUPLICATION_MARKERS
    )
    evidence_states_repetition = (
        "订单级优惠券" in folded_evidence
        and "重复" in folded_evidence
    )
    if (
        has_order_coupon_scope
        and has_duplication_relation
        and evidence_states_repetition
    ):
        return 1.0
    return 0.0


def _generic_section_penalty(section: str) -> float:
    folded = (section or "").casefold()
    return float(
        any(
            marker.casefold() in folded
            for marker in _GENERIC_SECTION_MARKERS
        )
    )


def _text_features(text: str) -> set[str]:
    normalized = (text or "").casefold()
    features: set[str] = set()
    for token in _TEXT_TOKEN_PATTERN.findall(normalized):
        if len(token) >= 2:
            features.add(token)
        for width in (2, 3, 4):
            features.update(
                token[index : index + width]
                for index in range(len(token) - width + 1)
            )
    return features


def _split_long_text(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]

    paragraphs = [part.strip() for part in text.split("\n\n") if part.strip()]
    if len(paragraphs) <= 1:
        return [
            text[index : index + max_chars].strip()
            for index in range(0, len(text), max_chars)
            if text[index : index + max_chars].strip()
        ]

    parts: list[str] = []
    current = ""
    for paragraph in paragraphs:
        candidate = f"{current}\n\n{paragraph}".strip()
        if current and len(candidate) > max_chars:
            parts.append(current)
            current = paragraph
        else:
            current = candidate
    if current:
        parts.append(current)
    return parts


def _has_body_text(lines: Sequence[str]) -> bool:
    return any(
        line.strip() and not re.match(r"^#{1,3}\s+", line)
        for line in lines
    )


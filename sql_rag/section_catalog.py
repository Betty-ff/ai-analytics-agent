"""Structured catalog describing knowledge sections rather than user phrasing."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Mapping, Sequence

from .knowledge_base import KnowledgeChunk, split_markdown_document


_TABLE_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_])(orders|customers|products|order_items|returns)"
    r"(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_FIELD_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_])"
    r"(orders|customers|products|order_items|returns)"
    r"\.[A-Za-z_][A-Za-z0-9_]*",
    re.IGNORECASE,
)
_TOKEN_PATTERN = re.compile(r"[0-9a-z\u4e00-\u9fff]+")
_GRAIN_MARKERS = (
    "粒度",
    "主键",
    "唯一业务键",
    "一行",
    "订单明细",
    "订单商品",
)
_TIME_MARKERS = (
    "历史",
    "快照",
    "当前",
    "成交时",
    "下单时",
    "当时",
)
_LIMITATION_MARKERS = (
    "不能",
    "缺少",
    "没有",
    "无法",
    "限制",
    "风险",
    "不可",
)
_GENERIC_METADATA_VALUES = {
    "正文",
    "字段",
    "键",
    "业务用途",
    "数据粒度",
    "可支持指标",
    "风险和限制",
}
_BUSINESS_TERM_ALIASES = (
    ("目录价", "当前标价"),
    ("实付金额", "成交价格"),
    ("实际支付金额", "成交价格"),
    ("退款总额", "退款金额"),
    ("重复购买客户占比", "复购率"),
    ("商品表", "products"),
    ("订单表", "orders"),
    ("客户表", "customers"),
    ("退货表", "returns"),
    ("商品明细", "order_items"),
    ("订单明细", "order_items"),
    ("从前", "历史"),
    ("当时", "历史"),
)


@dataclass(frozen=True)
class SectionCatalogEntry:
    source: str
    section: str
    section_type: str
    tables: tuple[str, ...]
    fields: tuple[str, ...]
    business_concepts: tuple[str, ...]
    time_attributes: tuple[str, ...]
    grain: str
    limitation_types: tuple[str, ...]
    keywords: tuple[str, ...]
    content_summary: str

    def to_dict(self) -> dict:
        return asdict(self)


def build_section_catalog(
    documents: Mapping[str, str],
    *,
    chunks: Sequence[KnowledgeChunk] | None = None,
) -> list[SectionCatalogEntry]:
    """Build metadata entries from Markdown documents and their chunks."""
    active_chunks = list(chunks or [])
    if not active_chunks:
        for source, text in documents.items():
            active_chunks.extend(split_markdown_document(text, source))
    entries: list[SectionCatalogEntry] = []
    for chunk in active_chunks:
        text = f"{chunk.section}\n{chunk.text}"
        tables = _unique_match(_TABLE_PATTERN, text, lower=True)
        fields = _unique_match(_FIELD_PATTERN, text, lower=True)
        entries.append(
            SectionCatalogEntry(
                source=chunk.source,
                section=chunk.section,
                section_type=_section_type(chunk),
                tables=tuple(tables),
                fields=tuple(fields),
                business_concepts=tuple(_business_concepts(chunk)),
                time_attributes=tuple(
                    marker
                    for marker in _TIME_MARKERS
                    if marker in text
                ),
                grain=(
                    "business_key_or_detail"
                    if _contains_any(text, _GRAIN_MARKERS)
                    else ""
                ),
                limitation_types=tuple(
                    marker
                    for marker in _LIMITATION_MARKERS
                    if marker in text
                ),
                keywords=_content_keywords(chunk.text),
                content_summary=chunk.text[:280],
            )
        )
    return entries


def score_section_metadata(
    query: str,
    entry: SectionCatalogEntry,
) -> float:
    """Score catalog metadata independently from a concrete sentence rule."""
    query_features = _text_features(_normalize_business_terms(query))
    if not query_features:
        return 0.0
    concept_features = _text_features(
        "\n".join(
            [
                entry.section,
                *entry.business_concepts,
                *entry.tables,
                *entry.fields,
                *entry.time_attributes,
                *entry.keywords,
                entry.content_summary,
            ]
        )
    )
    overlap = len(query_features & concept_features)
    base = overlap / max(1, len(query_features))
    source_boost = {
        "data_limitations": 0.08,
        "schema_card": 0.05,
        "metric_dictionary": 0.04,
        "analysis_report": 0.02,
    }.get(entry.source, 0.0)
    direct_match = _direct_metadata_match(
        _normalize_business_terms(query),
        entry,
    )
    return round(
        min(
            1.0,
            base + source_boost + 0.35 * direct_match
            if overlap
            else 0.0,
        ),
        6,
    )


def write_section_catalog(
    entries: Sequence[SectionCatalogEntry],
    path: str | Path,
) -> None:
    output = {
        "version": 1,
        "description": (
            "Structured descriptions of knowledge sections. "
            "Entries describe source knowledge, not user sentences."
        ),
        "sections": [entry.to_dict() for entry in entries],
    }
    Path(path).write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _section_type(chunk: KnowledgeChunk) -> str:
    text = chunk.text.casefold()
    if chunk.source == "data_limitations":
        return "limitation"
    if "字段" in chunk.section or "schema" in text:
        return "schema"
    if "指标" in chunk.section or "定义" in text:
        return "metric"
    if "风险" in chunk.section or "限制" in text:
        return "risk"
    return "analysis"


def _business_concepts(chunk: KnowledgeChunk) -> list[str]:
    concepts = []
    for part in re.split(r"[/|：:\n]", chunk.section):
        normalized = part.strip()
        if 1 < len(normalized) <= 40:
            concepts.append(normalized)
    return list(dict.fromkeys(concepts))


def _unique_match(
    pattern: re.Pattern[str],
    text: str,
    *,
    lower: bool = False,
) -> list[str]:
    values = []
    for match in pattern.finditer(text or ""):
        value = match.group(0)
        values.append(value.casefold() if lower else value)
    return list(dict.fromkeys(values))


def _contains_any(text: str, markers: Sequence[str]) -> bool:
    folded = (text or "").casefold()
    return any(marker.casefold() in folded for marker in markers)


def _text_features(text: str) -> set[str]:
    normalized = (text or "").casefold()
    features: set[str] = set()
    for token in _TOKEN_PATTERN.findall(normalized):
        if len(token) >= 2:
            features.add(token)
        for width in (2, 3, 4):
            features.update(
                token[index : index + width]
                for index in range(len(token) - width + 1)
            )
    return features


def _content_keywords(text: str, *, limit: int = 120) -> tuple[str, ...]:
    counts: dict[str, int] = {}
    for token in _TOKEN_PATTERN.findall((text or "").casefold()):
        if len(token) >= 2:
            counts[token] = counts.get(token, 0) + 1
        for width in (2, 3, 4):
            for index in range(len(token) - width + 1):
                gram = token[index : index + width]
                counts[gram] = counts.get(gram, 0) + 1
    ranked = sorted(
        counts,
        key=lambda value: (counts[value], len(value), value),
        reverse=True,
    )
    return tuple(ranked[:limit])


def _normalize_business_terms(text: str) -> str:
    normalized = text or ""
    for source, target in _BUSINESS_TERM_ALIASES:
        normalized = normalized.replace(source, target)
    return normalized


def _direct_metadata_match(
    query: str,
    entry: SectionCatalogEntry,
) -> float:
    normalized_query = re.sub(r"\s+", "", query.casefold())
    leaf = entry.section.rsplit("/", 1)[-1].strip()
    values = {
        leaf,
        *entry.business_concepts,
        *entry.tables,
        *entry.fields,
    }
    for value in values:
        normalized_value = re.sub(
            r"\s+",
            "",
            _normalize_business_terms(value).casefold(),
        )
        if (
            len(normalized_value) < 2
            or normalized_value in _GENERIC_METADATA_VALUES
        ):
            continue
        if normalized_value in normalized_query:
            return 1.0
    return 0.0

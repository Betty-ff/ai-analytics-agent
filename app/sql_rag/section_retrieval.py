"""Experimental section-level reranking using curated business metadata."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from app.config import resolve_knowledge_file
from .knowledge_base import SearchResult


_DEFAULT_RULES_PATH = Path(resolve_knowledge_file("section_retrieval_rules.json"))
_QUERY_ALIASES = (
    ("当前商品成本", "当前成本"),
    ("成交时的成本", "成交时成本"),
    ("唯一标识", "唯一业务键"),
)


@dataclass(frozen=True)
class SectionRule:
    id: str
    source: str
    section_contains: str
    boost: float
    terms_any: tuple[str, ...]
    terms_all: tuple[str, ...]
    any_groups: tuple[tuple[str, ...], ...]


def load_section_rules(
    path: str | Path = _DEFAULT_RULES_PATH,
) -> list[SectionRule]:
    """Load section-level retrieval rules from JSON."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    rules = []
    for item in payload.get("rules", []):
        rules.append(
            SectionRule(
                id=str(item.get("id", "")),
                source=str(item.get("source", "")),
                section_contains=str(item.get("section_contains", "")),
                boost=float(item.get("boost", 0.0)),
                terms_any=tuple(
                    str(term).casefold()
                    for term in item.get("terms_any", [])
                ),
                terms_all=tuple(
                    str(term).casefold()
                    for term in item.get("terms_all", [])
                ),
                any_groups=tuple(
                    tuple(str(term).casefold() for term in group)
                    for group in item.get("any_groups", [])
                ),
            )
        )
    return rules


def rerank_with_section_rules(
    question: str,
    results: Sequence[SearchResult],
    *,
    rules: Sequence[SectionRule] | None = None,
    top_k: int | None = None,
) -> list[SearchResult]:
    """Add section metadata boosts and return the reranked candidates."""
    active_rules = list(rules) if rules is not None else load_section_rules()
    matched_rules = [
        rule for rule in active_rules if _rule_matches(question, rule)
    ]
    reranked: list[SearchResult] = []
    for result in results:
        boost = _section_boost(result, matched_rules)
        components = dict(result.score_components)
        components["section_metadata_boost"] = boost
        reranked.append(
            SearchResult(
                source=result.source,
                section=result.section,
                text=result.text,
                score=round(result.score + boost, 6),
                score_components=components,
            )
        )
    reranked.sort(
        key=lambda result: (
            result.score,
            result.score_components.get("base_similarity", 0.0),
        ),
        reverse=True,
    )
    return reranked[:top_k] if top_k is not None else reranked


def _rule_matches(question: str, rule: SectionRule) -> bool:
    folded = _normalize_rule_query(question)
    if rule.terms_all and not all(term in folded for term in rule.terms_all):
        return False
    if rule.terms_any and not any(term in folded for term in rule.terms_any):
        return False
    if any(
        not any(term in folded for term in group)
        for group in rule.any_groups
        if group
    ):
        return False
    return True


def _normalize_rule_query(question: str) -> str:
    folded = (question or "").casefold()
    for source, target in _QUERY_ALIASES:
        folded = folded.replace(source.casefold(), target.casefold())
    return folded


def _section_boost(
    result: SearchResult,
    matched_rules: Sequence[SectionRule],
) -> float:
    matching = [
        rule.boost
        for rule in matched_rules
        if rule.source == result.source
        and rule.section_contains.casefold()
        in result.section.casefold()
    ]
    return round(max(matching, default=0.0), 6)

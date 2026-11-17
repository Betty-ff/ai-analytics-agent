"""Independent evidence sufficiency verifier for hybrid retrieval."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from typing import Any

from .knowledge_base import SearchResult, _text_features


_IDENTIFIER_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")
_GENERIC_IDENTIFIERS = {"sku"}


def verify_evidence(
    question: str,
    results: Sequence[SearchResult],
    *,
    llm: Callable[[str], str] | None = None,
    minimum_score: float = 0.20,
    sufficient_score: float = 0.38,
) -> dict[str, Any]:
    """Combine structured fields, retrieval score, coverage, and LLM judge."""
    if not results:
        return _verdict(
            "no_results",
            "没有检索到相关知识片段",
            results,
        )

    evidence_text = "\n".join(
        f"{result.section}\n{result.text}" for result in results
    ).casefold()
    identifiers = _extract_identifiers(question)
    matched_identifiers = [
        identifier
        for identifier in identifiers
        if _identifier_is_supported(identifier, evidence_text)
    ]
    missing_identifiers = [
        identifier
        for identifier in identifiers
        if identifier not in matched_identifiers
    ]
    strict_missing_identifiers = [
        identifier
        for identifier in missing_identifiers
        if _is_strict_identifier(identifier)
    ]
    if strict_missing_identifiers:
        verdict = _verdict(
            "insufficient_knowledge",
            "证据缺少问题中的关键标识符："
            + "、".join(strict_missing_identifiers),
            results,
        )
        verdict["matched_identifiers"] = matched_identifiers
        verdict["missing_identifiers"] = missing_identifiers
        verdict["strict_missing_identifiers"] = strict_missing_identifiers
        return verdict

    top_score = float(results[0].score)
    concept_coverage = _concept_coverage(question, results)
    source_priority = max(
        float(result.score_components.get("source_priority", 0.0))
        for result in results
    )
    top_metadata = max(
        float(result.score_components.get("section_metadata", 0.0))
        for result in results
    )
    if source_priority >= 0.8:
        status = "ok"
        reason = "高优先级知识来源覆盖了问题意图"
    elif top_score < minimum_score and concept_coverage < 0.15:
        return _verdict(
            "insufficient_knowledge",
            "混合检索分数和概念覆盖率都偏低",
            results,
            matched_identifiers,
        )
    elif (
        top_score < sufficient_score
        or concept_coverage < 0.20
        or top_metadata < 0.05
    ):
        status = "weak_evidence"
        reason = "仅找到部分相关证据，关键条件可能不完整"
    else:
        status = "ok"
        reason = "混合检索与结构化元数据达到最低充分性要求"

    if llm is not None:
        llm_verdict = _llm_sufficiency(question, results, llm)
        if llm_verdict.get("sufficient") is False:
            status = (
                "insufficient_knowledge"
                if llm_verdict.get("missing_core_fact")
                else "weak_evidence"
            )
            reason = str(
                llm_verdict.get("reason")
                or "LLM 判断证据不足以回答"
            )

    return _verdict(
        status,
        reason,
        results,
        matched_identifiers,
        concept_coverage=concept_coverage,
        missing_identifiers=missing_identifiers,
        strict_missing_identifiers=strict_missing_identifiers,
    )


def _verdict(
    status: str,
    reason: str,
    results: Sequence[SearchResult],
    matched_identifiers: Sequence[str] | None = None,
    *,
    concept_coverage: float | None = None,
    missing_identifiers: Sequence[str] | None = None,
    strict_missing_identifiers: Sequence[str] | None = None,
) -> dict[str, Any]:
    return {
        "status": status,
        "reason": reason,
        "top_score": float(results[0].score) if results else 0.0,
        "query_coverage": (
            round(concept_coverage, 6)
            if concept_coverage is not None
            else _concept_coverage("", results)
        ),
        "matched_identifiers": list(matched_identifiers or []),
        "missing_identifiers": list(missing_identifiers or []),
        "strict_missing_identifiers": list(
            strict_missing_identifiers or []
        ),
        "source_priority": (
            max(
                float(
                    result.score_components.get(
                        "source_priority",
                        0.0,
                    )
                )
                for result in results
            )
            if results
            else 0.0
        ),
    }


def _concept_coverage(
    question: str,
    results: Sequence[SearchResult],
) -> float:
    query_features = _text_features(question)
    if not query_features:
        return 0.0
    evidence_features: set[str] = set()
    for result in results:
        evidence_features.update(
            _text_features(f"{result.section}\n{result.text}")
        )
    return len(query_features & evidence_features) / len(query_features)


def _extract_identifiers(text: str) -> list[str]:
    identifiers: list[str] = []
    for match in _IDENTIFIER_PATTERN.finditer(text or ""):
        value = match.group(0)
        folded = value.casefold()
        if (
            len(value) < 2
            or folded in _GENERIC_IDENTIFIERS
            or folded in {
                identifier.casefold() for identifier in identifiers
            }
        ):
            continue
        identifiers.append(value)
    return identifiers


def _identifier_is_supported(identifier: str, evidence_text: str) -> bool:
    folded_identifier = identifier.casefold()
    if folded_identifier in evidence_text:
        return True
    if "." not in folded_identifier:
        return False
    qualifier, field = folded_identifier.rsplit(".", 1)
    return bool(
        qualifier in evidence_text
        and re.search(
            rf"(?<![A-Za-z0-9_]){re.escape(field)}"
            rf"(?![A-Za-z0-9_])",
            evidence_text,
        )
    )


def _is_strict_identifier(identifier: str) -> bool:
    """Only field-like identifiers hard-block otherwise valid evidence."""
    return "." in identifier or "_" in identifier


def _llm_sufficiency(
    question: str,
    results: Sequence[SearchResult],
    llm: Callable[[str], str],
) -> dict[str, Any]:
    evidence = "\n\n".join(
        f"[{result.source} / {result.section}]\n{result.text}"
        for result in results[:5]
    )
    prompt = f"""判断检索证据是否足够回答问题。
只输出严格 JSON：
{{
  "sufficient": true,
  "missing_core_fact": false,
  "reason": "简短理由"
}}

问题：
{json.dumps(question, ensure_ascii=False)}

证据：
{evidence}
"""
    try:
        payload = json.loads(llm(prompt))
        if not isinstance(payload, dict):
            return {}
        return payload
    except Exception:
        return {}

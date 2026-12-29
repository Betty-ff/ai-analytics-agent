"""Verified Queries (L0) matcher and guarded executor.

Security and precision rules:
1. Write-time and execution-time read-only SQL validation (``validate_readonly_sql``
   and ``run_approved_sql`` with SQLite Authorizer).
2. Two-tier high-confidence matching (0 extra LLM calls):
   - Tier A (``exact``): normalized question equals pattern or any alias (score=1.0).
   - Tier B (``similarity``): combined bigram Jaccard + ``SequenceMatcher`` >= ``min_confidence``,
     allowed ONLY when numeric tokens and (when ``db_path`` is provided) entity-linked
     ``(column, canonical_value)`` sets match identically. Ambiguous near-ties are rejected.
"""
from __future__ import annotations

import difflib
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .entity_linking import link_question_entities
from .query_tool import run_approved_sql
from .sql_guard import validate_readonly_sql

_PUNCT_SPACE_RE = re.compile(r"[\s\u3000,，。！？!?；;：:、（）()\[\]【】\"'“”‘’·`~@#$%^&*_+=|\\/<>《》]+")
_NUMBER_TOKEN_RE = re.compile(r"\d+(?:\.\d+)?")


def normalize_question(text: str) -> str:
    """Normalize a question for exact and similarity matching."""
    cleaned = _PUNCT_SPACE_RE.sub("", str(text or "").strip().lower())
    return cleaned


def _extract_numbers(text: str) -> tuple[str, ...]:
    return tuple(sorted(_NUMBER_TOKEN_RE.findall(str(text or ""))))


def _bigrams(text: str) -> set[str]:
    if len(text) < 2:
        return {text} if text else set()
    return {text[i : i + 2] for i in range(len(text) - 1)}


def _similarity_score(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    bg_a = _bigrams(a)
    bg_b = _bigrams(b)
    union = bg_a | bg_b
    jaccard = (len(bg_a & bg_b) / len(union)) if union else 0.0
    seq_ratio = difflib.SequenceMatcher(None, a, b).ratio()
    return 0.5 * jaccard + 0.5 * seq_ratio


def _parse_aliases(candidate: Mapping[str, Any]) -> list[str]:
    raw = candidate.get("aliases")
    if isinstance(raw, list):
        return [str(a).strip() for a in raw if str(a).strip()]
    raw_json = candidate.get("aliases_json")
    if isinstance(raw_json, str) and raw_json.strip():
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, list):
                return [str(a).strip() for a in parsed if str(a).strip()]
        except json.JSONDecodeError:
            return []
    return []


def _entity_signature(
    text: str,
    db_path: str | Path | None,
    schema_pack: str,
) -> frozenset[tuple[str, str]]:
    if not db_path:
        return frozenset()
    try:
        matches = link_question_entities(text, db_path, schema_pack=schema_pack)
    except Exception:
        return frozenset()
    return frozenset((m.column.lower(), m.canonical_value) for m in matches if m.score >= 0.85)


def match_verified_query(
    question: str,
    candidates: Sequence[Mapping[str, Any]],
    *,
    db_path: str | Path | None = None,
    schema_pack: str = "builtin",
    min_confidence: float = 0.88,
) -> dict[str, Any] | None:
    """Return the single best high-confidence verified query match, or None."""
    norm_q = normalize_question(question)
    if not norm_q or not candidates:
        return None

    # Tier A: exact normalized match on question_pattern or any alias
    exact_hits: list[dict[str, Any]] = []
    for cand in candidates:
        if str(cand.get("status", "active")) != "active":
            continue
        pattern = str(cand.get("question_pattern") or "")
        norm_p = str(cand.get("normalized_question") or normalize_question(pattern))
        aliases = _parse_aliases(cand)
        alias_norms = [normalize_question(a) for a in aliases]
        if norm_q == norm_p or norm_q in alias_norms:
            exact_hits.append(
                {
                    **dict(cand),
                    "confidence": 1.0,
                    "match_type": "exact",
                }
            )
    if exact_hits:
        # Prefer dataset-specific templates over pack-wide templates when both match
        exact_hits.sort(
            key=lambda c: (0 if c.get("dataset_id") else 1, -int(c.get("hit_count") or 0))
        )
        return exact_hits[0]

    # Tier B: conservative high-similarity match with strict numeric & entity equality
    q_numbers = _extract_numbers(question)
    q_entities = _entity_signature(question, db_path, schema_pack)

    scored: list[tuple[float, dict[str, Any]]] = []
    for cand in candidates:
        if str(cand.get("status", "active")) != "active":
            continue
        pattern = str(cand.get("question_pattern") or "")
        aliases = _parse_aliases(cand)
        phrases = [pattern, *aliases]

        best_cand_score = 0.0
        for phrase in phrases:
            norm_p = normalize_question(phrase)
            if not norm_p:
                continue
            # Reject mismatch on numeric/date tokens (e.g., 2023 vs 2024, top5 vs top10)
            if _extract_numbers(phrase) != q_numbers:
                continue
            # Reject mismatch on linked entity values (e.g., 广州GMV vs 总GMV, SP vs RJ)
            if db_path and _entity_signature(phrase, db_path, schema_pack) != q_entities:
                continue
            score = _similarity_score(norm_q, norm_p)
            if score > best_cand_score:
                best_cand_score = score

        if best_cand_score >= min_confidence:
            scored.append(
                (
                    best_cand_score,
                    {
                        **dict(cand),
                        "confidence": round(best_cand_score, 4),
                        "match_type": "similarity",
                    },
                )
            )

    if not scored:
        return None

    scored.sort(key=lambda item: (item[0], 1 if item[1].get("dataset_id") else 0), reverse=True)
    top_score, top_match = scored[0]
    if len(scored) >= 2:
        second_score = scored[1][0]
        if (top_score - second_score) < 0.02 and top_score < 0.95:
            return None
    return top_match


def execute_verified_query(
    matched: Mapping[str, Any],
    db_path: str | Path,
    *,
    max_rows: int = 100,
    timeout_seconds: float = 20.0,
) -> dict[str, Any]:
    """Validate and execute a matched verified query through the read-only SQL guard."""
    raw_sql = str(matched.get("sql_template") or "")
    safe_sql = validate_readonly_sql(raw_sql)
    result = run_approved_sql(
        db_path,
        safe_sql,
        max_rows=max_rows,
        timeout_seconds=timeout_seconds,
    )
    vq_id = matched.get("id")
    vq_title = str(matched.get("title") or "")
    return {
        "status": "ok",
        **result,
        "sql": safe_sql,
        "source": "verified_query",
        "verified_query_id": str(vq_id) if vq_id is not None else None,
        "verified_query_title": vq_title,
        "confidence": float(matched.get("confidence", 1.0)),
        "match_type": str(matched.get("match_type") or "exact"),
        "metric_id": None,
        "metric_name": vq_title or None,
    }

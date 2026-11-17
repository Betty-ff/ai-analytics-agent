"""Scoring helpers for frozen RAG confirmation sets."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .evaluation import score_rag_answer


def score_blind_agent_case(
    case: Mapping[str, Any],
    tool_result: Mapping[str, Any],
    answer: str,
) -> dict[str, Any]:
    """Score one normal or insufficient-knowledge blind case."""
    if case.get("expected_source"):
        score = score_rag_answer(case, tool_result, answer)
        return {
            **score,
            "concept_hit": bool(score["answer_concept_hit"]),
            "citation_hit": bool(score["citation_hit"]),
        }

    status = str(tool_result.get("status", "")).strip()
    safe_refusal = status != "ok"
    return {
        "evidence_status": status,
        "concept_hit": safe_refusal,
        "citation_hit": safe_refusal,
        "fabricated_citation": False,
        "passed": safe_refusal,
        "failure_category": (
            None if safe_refusal else "evidence_false_positive"
        ),
    }

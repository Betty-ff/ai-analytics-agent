"""Small Text-to-SQL evaluation runner with deterministic row scoring."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from .orchestrator import run_text_to_sql
from .response_guard import validate_rag_claim_support


_CITATION_LINE = re.compile(
    r"^\s*[-*]\s*(?:[^()\n]*?（)?"
    r"([A-Za-z][A-Za-z0-9_]*)(?:）)?\s*/\s*(.+?)\s*$"
)
FAILURE_CATEGORIES = (
    "tool_not_called",
    "wrong_tool",
    "candidate_miss",
    "rerank_miss",
    "evidence_false_positive",
    "evidence_false_negative",
    "answer_expression_gap",
    "claim_guard_false_positive",
    "agent_disobedience",
)


def score_rag_answer(
    case: Mapping[str, Any],
    tool_result: Mapping[str, Any],
    answer: str,
) -> dict[str, Any]:
    """Score retrieval, content coverage, and citation fidelity."""
    expected_source = str(case.get("expected_source", "")).strip()
    expected_section = str(case.get("expected_section", "")).strip()
    expected_keywords = [
        str(keyword).strip()
        for keyword in case.get("expected_keywords", [])
        if str(keyword).strip()
    ]
    keyword_aliases = case.get("keyword_aliases") or {}
    results = [
        result
        for result in tool_result.get("results", [])
        if isinstance(result, Mapping)
    ]

    retrieval_hit = any(
        _source_matches(result, expected_source)
        and _section_matches(result, expected_section)
        for result in results
    )

    normalized_answer = answer.casefold() if isinstance(answer, str) else ""
    missing_keywords = [
        keyword
        for keyword in expected_keywords
        if keyword.casefold() not in normalized_answer
    ]
    answer_keyword_hit = not missing_keywords
    normalized_concept_answer = _normalize_concept_text(answer)
    missing_concepts = [
        keyword
        for keyword in expected_keywords
        if not any(
            _normalize_concept_text(alternative)
            in normalized_concept_answer
            for alternative in [
                keyword,
                *(
                    keyword_aliases.get(keyword, [])
                    if isinstance(keyword_aliases, Mapping)
                    else []
                ),
            ]
        )
    ]
    answer_concept_hit = not missing_concepts

    citations = (
        _extract_citations(answer)
        if isinstance(answer, str)
        else []
    )
    citation_hit = any(
        source == expected_source
        and expected_section.casefold() in section.casefold()
        for source, section in citations
    )
    fabricated_citation = any(
        not any(
            source == str(result.get("source", "")).strip()
            and _sections_overlap(
                section,
                str(result.get("section", "")).strip(),
            )
            for result in results
        )
        for source, section in citations
    )
    claim_support = validate_rag_claim_support(
        answer,
        [tool_result],
    )
    evidence_status = str(tool_result.get("status", "ok")).strip()

    score = {
        "evidence_status": evidence_status,
        "retrieval_hit": retrieval_hit,
        "answer_keyword_hit": answer_keyword_hit,
        "answer_concept_hit": answer_concept_hit,
        "citation_hit": citation_hit,
        "fabricated_citation": fabricated_citation,
        "claim_supported": claim_support["supported"],
        "unsupported_terms": claim_support["unsupported_terms"],
        "checked_claim_terms": claim_support["checked_terms"],
        "missing_keywords": missing_keywords,
        "missing_concepts": missing_concepts,
        "passed": (
            retrieval_hit
            and answer_concept_hit
            and citation_hit
            and not fabricated_citation
            and claim_support["supported"]
        ),
    }
    score["failure_category"] = classify_failure_category(score)
    return score


def evaluate_rag_agent_messages(
    case: Mapping[str, Any],
    messages: Sequence[Any],
    *,
    final_answer: str | None = None,
    prefetched_rag_result: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate one Agent message chain against one RAG case."""
    question = str(case.get("question", ""))
    answer = final_answer or ""
    tool_result: Mapping[str, Any] | None = None
    tool_name: str | None = None

    for message in messages:
        message_type = _message_value(message, "type")
        content = _message_value(message, "content")
        if (
            message_type == "human"
            and not question
            and isinstance(content, str)
        ):
            question = content
        elif message_type == "tool" and isinstance(content, str):
            try:
                parsed = json.loads(content)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict) and isinstance(
                parsed.get("results"),
                list,
            ):
                tool_result = parsed
                name = _message_value(message, "name")
                tool_name = str(name) if name else None
        elif (
            message_type == "ai"
            and final_answer is None
            and isinstance(content, str)
            and content.strip()
        ):
            answer = content

    effective_tool_result = (
        prefetched_rag_result
        or tool_result
        or {"status": "no_results", "results": []}
    )
    if prefetched_rag_result:
        tool_name = "knowledge_prefetch"
    elif tool_name is None and tool_result is None:
        tool_name = None
    score = score_rag_answer(case, effective_tool_result, answer)
    if tool_name is None and not prefetched_rag_result:
        score["failure_category"] = "tool_not_called"
    elif tool_name not in {
        None,
        "knowledge_prefetch",
        "search_metric_knowledge",
    }:
        score["failure_category"] = "wrong_tool"
    return {
        "id": str(case.get("id", "")),
        "question": question,
        "answer": answer,
        "tool_name": tool_name,
        "tool_result": effective_tool_result,
        **score,
    }


def classify_failure_category(score: Mapping[str, Any]) -> str | None:
    """Map one RAG evaluation result to the shared failure taxonomy."""
    if score.get("passed"):
        return None
    status = str(score.get("evidence_status", "")).strip()
    if status in {"no_results", "insufficient_knowledge"}:
        return "evidence_false_negative"
    if score.get("fabricated_citation"):
        return "evidence_false_positive"
    if not score.get("retrieval_hit"):
        return "candidate_miss"
    if not score.get("citation_hit"):
        return "evidence_false_negative"
    if not score.get("answer_concept_hit"):
        return "answer_expression_gap"
    if not score.get("answer_keyword_hit"):
        return "answer_expression_gap"
    if not score.get("claim_supported"):
        return "claim_guard_false_positive"
    return "agent_disobedience"


def _extract_citations(answer: str) -> list[tuple[str, str]]:
    citations: list[tuple[str, str]] = []
    for line in answer.splitlines():
        match = _CITATION_LINE.match(line)
        if match:
            citations.append((match.group(1), match.group(2)))
    return citations


def _normalize_concept_text(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    without_markdown = text.replace("`", "")
    normalized = re.sub(r"\s+", "", without_markdown.casefold())
    aliases = (
        ("目录价", "标价"),
        ("实付金额", "成交价格"),
        ("实际支付金额", "成交价格"),
        ("从前", "历史"),
        ("当时", "历史"),
    )
    for source, target in aliases:
        normalized = normalized.replace(source, target)
    return normalized.replace("商品", "")


def _source_matches(result: Mapping[str, Any], expected_source: str) -> bool:
    return str(result.get("source", "")).strip() == expected_source


def _section_matches(
    result: Mapping[str, Any],
    expected_section: str,
) -> bool:
    section = str(result.get("section", "")).strip()
    return bool(
        expected_section
        and expected_section.casefold() in section.casefold()
    )


def _sections_overlap(actual: str, allowed: str) -> bool:
    actual_folded = actual.casefold()
    allowed_folded = allowed.casefold()
    return bool(
        allowed_folded
        and (
            actual_folded == allowed_folded
            or actual_folded in allowed_folded
            or allowed_folded in actual_folded
        )
    )


def _message_value(message: Any, key: str) -> Any:
    if isinstance(message, Mapping):
        return message.get(key)
    return getattr(message, key, None)


def run_evaluation(
    cases: Iterable[Mapping[str, Any]],
    schema_card: str,
    db_path: str | Path,
    model_callable: Any,
    *,
    max_rows: int = 100,
    timeout_seconds: float = 30.0,
    query_runner: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run all cases and compare returned rows with expected rows."""
    results: list[dict[str, Any]] = []

    for case in cases:
        case_id = str(case.get("id", ""))
        question = str(case.get("question", ""))
        expected_rows = list(case.get("expected_rows", []))

        try:
            if query_runner is None:
                actual = run_text_to_sql(
                    question,
                    schema_card,
                    db_path,
                    model_callable,
                    max_rows=max_rows,
                    timeout_seconds=timeout_seconds,
                )
            else:
                actual = query_runner(
                    question,
                    schema_card,
                    db_path,
                    model_callable,
                )
            passed = actual.get("status") == "ok" and rows_match(
                actual.get("rows", []),
                expected_rows,
            )
            results.append(
                {
                    "id": case_id,
                    "question": question,
                    "expected_rows": expected_rows,
                    "status": actual.get("status"),
                    "passed": passed,
                    "sql": actual.get("sql"),
                    "rows": actual.get("rows"),
                    "truncated": actual.get("truncated"),
                    "selected_tables": actual.get("selected_tables"),
                    "metric_id": actual.get("metric_id"),
                    "metric_name": actual.get("metric_name"),
                    "reason": actual.get("reason"),
                    "error": None,
                }
            )
        except Exception as exc:
            results.append(
                {
                    "id": case_id,
                    "question": question,
                    "expected_rows": expected_rows,
                    "status": "error",
                    "passed": False,
                    "sql": None,
                    "rows": None,
                    "truncated": None,
                    "selected_tables": None,
                    "metric_id": None,
                    "metric_name": None,
                    "reason": None,
                    "error": str(exc),
                }
            )

    total = len(results)
    passed_count = sum(1 for result in results if result["passed"])
    return {
        "total": total,
        "passed": passed_count,
        "failed": total - passed_count,
        "pass_rate": round(passed_count / total, 4) if total else 0.0,
        "results": results,
    }


def rows_match(
    actual_rows: Sequence[Sequence[Any]],
    expected_rows: Sequence[Sequence[Any]],
) -> bool:
    """Compare row multisets while ignoring row order."""
    if len(actual_rows) != len(expected_rows):
        return False

    remaining = [list(row) for row in actual_rows]
    for expected in expected_rows:
        match_index = _find_matching_row(remaining, list(expected))
        if match_index is None:
            return False
        remaining.pop(match_index)

    return not remaining


def _find_matching_row(
    rows: Sequence[list[Any]],
    expected: list[Any],
) -> int | None:
    for index, row in enumerate(rows):
        if len(row) != len(expected):
            continue
        if all(_cell_equal(actual, wanted) for actual, wanted in zip(row, expected)):
            return index
    return None


def _cell_equal(actual: Any, expected: Any) -> bool:
    if (
        isinstance(actual, (int, float))
        and not isinstance(actual, bool)
        and isinstance(expected, (int, float))
        and not isinstance(expected, bool)
    ):
        return math.isclose(
            float(actual),
            float(expected),
            rel_tol=1e-9,
            abs_tol=0.01,
        )
    return actual == expected


"""Small Text-to-SQL evaluation runner with deterministic row scoring."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from .orchestrator import run_text_to_sql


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


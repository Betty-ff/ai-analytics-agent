"""Semantic metric registry selection and controlled SQL execution."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .query_tool import run_approved_sql


def select_metric(
    question: str,
    metrics: Sequence[Mapping[str, Any]],
) -> Mapping[str, Any] | None:
    """Select the most specific metric by keyword coverage."""
    normalized_question = question.lower().strip()
    if not normalized_question:
        return None

    scored: list[tuple[int, int, int, int, Mapping[str, Any]]] = []
    for index, metric in enumerate(metrics):
        matched = [
            keyword
            for keyword in metric.get("keywords", [])
            if str(keyword).lower() in normalized_question
        ]
        if matched:
            longest = max(len(str(keyword)) for keyword in matched)
            total = sum(len(str(keyword)) for keyword in matched)
            priority = int(metric.get("priority", 50))
            scored.append((priority, longest, total, index, metric))

    if not scored:
        return None

    scored.sort(key=lambda item: (item[0], item[1], item[2], -item[3]), reverse=True)
    if len(scored) > 1 and scored[0][:3] == scored[1][:3]:
        return None
    return scored[0][4]


def execute_metric(
    metric: Mapping[str, Any],
    db_path: str | Path,
    *,
    max_rows: int = 100,
    timeout_seconds: float = 2.0,
) -> dict[str, Any]:
    """Execute one trusted metric SQL template."""
    result = run_approved_sql(
        db_path,
        str(metric["sql"]),
        max_rows=max_rows,
        timeout_seconds=timeout_seconds,
    )
    return {
        "status": "ok",
        **result,
        "metric_id": metric.get("id"),
        "metric_name": metric.get("name"),
    }


def run_metric_question(
    question: str,
    metrics: Sequence[Mapping[str, Any]],
    db_path: str | Path,
    *,
    max_rows: int = 100,
    timeout_seconds: float = 2.0,
) -> dict[str, Any]:
    """Match a natural-language question to a trusted metric and execute it."""
    metric = select_metric(question, metrics)
    if metric is None:
        return {
            "status": "unsupported",
            "sql": None,
            "reason": "没有匹配的受控指标模板",
        }
    return execute_metric(
        metric,
        db_path,
        max_rows=max_rows,
        timeout_seconds=timeout_seconds,
    )


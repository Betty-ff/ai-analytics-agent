"""Orchestration from natural-language question to guarded SQL results."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from .query_tool import run_approved_sql
from .text_to_sql import build_text_to_sql_prompt, parse_sql_candidate


def run_text_to_sql(
    question: str,
    schema_card: str,
    db_path: str | Path,
    model_callable: Callable[[str], str],
    *,
    max_rows: int = 100,
    timeout_seconds: float = 2.0,
) -> dict[str, Any]:
    """Generate SQL with an injected model and execute it through the guard."""
    if not callable(model_callable):
        raise TypeError("model_callable 必须可调用")

    prompt = build_text_to_sql_prompt(question, schema_card)
    model_output = model_callable(prompt)
    candidate = parse_sql_candidate(model_output)

    if candidate.status == "unanswerable":
        return {
            "status": "unanswerable",
            "sql": None,
            "reason": candidate.reason,
        }

    result = run_approved_sql(
        db_path,
        candidate.sql or "",
        max_rows=max_rows,
        timeout_seconds=timeout_seconds,
    )
    return {"status": "ok", **result}


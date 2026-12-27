"""Stable wrapper for executing developer-approved read-only SQL."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .sql_guard import execute_readonly_query


def run_approved_sql(
    db_path: str | Path,
    sql: str,
    *,
    max_rows: int = 100,
    timeout_seconds: float = 2.0,
) -> dict[str, Any]:
    """Execute explicitly provided SQL through the read-only guard."""
    result = execute_readonly_query(
        db_path,
        sql,
        max_rows=max_rows,
        timeout_seconds=timeout_seconds,
    )
    return {**result, "sql": sql}


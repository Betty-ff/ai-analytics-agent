"""Orchestration from natural-language question to guarded SQL results."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from .entity_linking import EntityLinkMatch, link_question_entities
from .query_tool import run_approved_sql
from .sql_semantic_verifier import diagnose_query_result, verify_sql_semantics
from .text_to_sql import TextToSQLParseError, build_text_to_sql_prompt, parse_sql_candidate


def _build_semantic_fix_prompt(
    original_prompt: str,
    candidate_sql: str,
    warnings: list[dict[str, str]],
) -> str:
    bullet_lines = [
        f"- [{w['code']}] {w['message']} 建议：{w['hint']}"
        for w in warnings
    ]
    issues = "\n".join(bullet_lines)
    return (
        f"{original_prompt}\n\n"
        f"上一版 SQL 检测到以下高风险语义问题：\n{issues}\n\n"
        f"上一版 SQL：\n```sql\n{candidate_sql}\n```\n\n"
        "请修正上述语义问题，仅输出一条修正后的只读 SQLite SELECT/WITH 语句，不要输出解释。"
    )


def run_text_to_sql(
    question: str,
    schema_card: str,
    db_path: str | Path,
    model_callable: Callable[[str], str],
    *,
    max_rows: int = 100,
    timeout_seconds: float = 2.0,
    enable_semantic_verify: bool = True,
    max_semantic_retries: int = 1,
    schema_pack: str = "builtin",
    enable_entity_linking: bool = True,
    entity_links: Sequence[EntityLinkMatch] | None = None,
) -> dict[str, Any]:
    """Generate SQL with an injected model, run semantic checks/retries, and execute through the guard."""
    if not callable(model_callable):
        raise TypeError("model_callable 必须可调用")

    resolved_links: list[EntityLinkMatch] = []
    if entity_links is not None:
        resolved_links = list(entity_links)
    elif enable_entity_linking:
        try:
            resolved_links = link_question_entities(
                question,
                db_path,
                schema_pack=schema_pack,
            )
        except Exception:
            resolved_links = []

    prompt = build_text_to_sql_prompt(
        question,
        schema_card,
        entity_hints=resolved_links or None,
    )
    model_output = model_callable(prompt)
    candidate = parse_sql_candidate(model_output)

    if candidate.status == "unanswerable":
        payload: dict[str, Any] = {
            "status": "unanswerable",
            "sql": None,
            "reason": candidate.reason,
        }
        if resolved_links:
            payload["entity_links"] = [m.to_dict() for m in resolved_links]
        return payload

    final_sql = candidate.sql or ""
    semantic_warnings: list[dict[str, str]] = []
    semantic_retried = False

    if enable_semantic_verify:
        semantic_warnings = verify_sql_semantics(final_sql, schema_pack=schema_pack)
        attempts = 0
        while attempts < max_semantic_retries:
            high_warnings = [w for w in semantic_warnings if w.get("severity") == "high"]
            if not high_warnings:
                break
            attempts += 1
            fix_prompt = _build_semantic_fix_prompt(prompt, final_sql, high_warnings)
            try:
                retry_output = model_callable(fix_prompt)
                retry_candidate = parse_sql_candidate(retry_output)
            except TextToSQLParseError:
                break
            if retry_candidate.status != "sql" or not retry_candidate.sql:
                break
            final_sql = retry_candidate.sql
            semantic_retried = True
            semantic_warnings = verify_sql_semantics(final_sql, schema_pack=schema_pack)

    result = run_approved_sql(
        db_path,
        final_sql,
        max_rows=max_rows,
        timeout_seconds=timeout_seconds,
    )
    extra: dict[str, Any] = {}
    if enable_semantic_verify:
        extra["semantic_warnings"] = semantic_warnings
        extra["semantic_retried"] = semantic_retried
        extra["result_diagnosis"] = diagnose_query_result(
            final_sql,
            result.get("rows") or [],
            db_path=db_path,
        )
    if resolved_links:
        extra["entity_links"] = [m.to_dict() for m in resolved_links]
    return {"status": "ok", **result, **extra}


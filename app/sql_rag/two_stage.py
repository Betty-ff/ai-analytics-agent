"""Two-stage Text-to-SQL experiment: table selection, then SQL generation."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from .orchestrator import run_text_to_sql


def select_relevant_tables(
    question: str,
    schema_context: Mapping[str, Any],
    model_callable: Callable[[str], str],
) -> list[str]:
    """Ask the model for relevant table names and fall back to all tables."""
    table_names = list(schema_context.get("tables", {}).keys())
    prompt = _build_table_selection_prompt(question, table_names)
    try:
        response = model_callable(prompt)
    except Exception:
        return table_names

    selected = _parse_table_names(response, table_names)
    return selected or table_names


def filter_schema_context(
    schema_context: Mapping[str, Any],
    selected_tables: Sequence[str],
) -> dict[str, Any]:
    """Keep selected tables and the relationships/examples that still apply."""
    selected = [
        table for table in selected_tables if table in schema_context.get("tables", {})
    ]
    selected_set = set(selected)
    filtered = copy.deepcopy(dict(schema_context))
    filtered["tables"] = {
        table: schema_context["tables"][table]
        for table in selected
    }

    relationships = []
    for relationship in schema_context.get("relationships", []):
        mentioned = _tables_mentioned(relationship, schema_context)
        if mentioned and mentioned.issubset(selected_set):
            relationships.append(relationship)
    filtered["relationships"] = relationships

    examples = []
    for example in schema_context.get("few_shot_examples", []):
        mentioned = _tables_mentioned(str(example.get("sql", "")), schema_context)
        if mentioned and mentioned.issubset(selected_set):
            examples.append(example)
    filtered["few_shot_examples"] = examples
    filtered["selected_tables"] = selected
    return filtered


def run_text_to_sql_two_stage(
    question: str,
    schema_context: Mapping[str, Any],
    db_path: str | Path,
    model_callable: Callable[[str], str],
    *,
    max_rows: int = 100,
    timeout_seconds: float = 30.0,
) -> dict[str, Any]:
    """Select relevant tables first, then run normal Text-to-SQL generation."""
    selected_tables = select_relevant_tables(
        question,
        schema_context,
        model_callable,
    )
    filtered = filter_schema_context(schema_context, selected_tables)
    filtered_schema = json.dumps(filtered, ensure_ascii=False, indent=2)
    result = run_text_to_sql(
        question,
        filtered_schema,
        db_path,
        model_callable,
        max_rows=max_rows,
        timeout_seconds=timeout_seconds,
    )
    return {**result, "selected_tables": selected_tables}


def _build_table_selection_prompt(question: str, table_names: Sequence[str]) -> str:
    return f"""你是 SQLite 数据库表选择器。

候选表名：
{", ".join(table_names)}

请根据用户问题选择生成 SQL 所需的最少表。
如需连接，必须同时选择连接两端的表。
只输出 JSON 数组，不要解释，不要 Markdown。

用户问题 JSON：
{json.dumps(question, ensure_ascii=False)}
"""


def _parse_table_names(
    response: str,
    table_names: Sequence[str],
) -> list[str]:
    if not isinstance(response, str) or not response.strip():
        return []

    text = response.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)

    raw_names: list[str] = []
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = None

    if isinstance(parsed, list):
        raw_names = [str(name) for name in parsed]
    else:
        raw_names = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text)

    lookup = {name.lower(): name for name in table_names}
    selected: list[str] = []
    for raw_name in raw_names:
        canonical = lookup.get(raw_name.strip().lower())
        if canonical and canonical not in selected:
            selected.append(canonical)
    return selected


def _tables_mentioned(
    text: str,
    schema_context: Mapping[str, Any],
) -> set[str]:
    mentioned = set()
    for table in schema_context.get("tables", {}):
        pattern = rf"(?<![A-Za-z0-9_]){re.escape(table)}(?![A-Za-z0-9_])"
        if re.search(pattern, text, flags=re.IGNORECASE):
            mentioned.add(table)
    return mentioned


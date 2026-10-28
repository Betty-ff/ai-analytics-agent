"""Ground final Agent answers in original string values returned by tools."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any


def extract_grounding_values(tool_result: Mapping[str, Any]) -> list[str]:
    """Extract non-empty string values from result rows."""
    values: list[str] = []
    for row in tool_result.get("rows") or []:
        for cell in row:
            if not isinstance(cell, str):
                continue
            value = cell.strip()
            if value and value not in values:
                values.append(value)
    return values


def validate_final_answer(answer: str, grounding_values: Sequence[str]) -> bool:
    """Require exact, case-sensitive preservation of grounding values."""
    if not isinstance(answer, str) or not answer.strip():
        return False

    for value in grounding_values:
        pattern = rf"(?<![A-Za-z0-9_]){re.escape(value)}(?![A-Za-z0-9_])"
        if not re.search(pattern, answer):
            return False
    return True


def ensure_grounded_answer(
    question: str,
    tool_result: Mapping[str, Any],
    draft_answer: str,
    model_callable: Callable[[str], str],
) -> str:
    """Repair an answer when it omits exact string values from tool rows."""
    grounding_values = extract_grounding_values(tool_result)
    if validate_final_answer(draft_answer, grounding_values):
        return draft_answer

    prompt = _build_repair_prompt(
        question,
        tool_result,
        draft_answer,
        grounding_values,
    )
    try:
        revised = model_callable(prompt).strip()
    except Exception:
        revised = ""

    if revised and validate_final_answer(revised, grounding_values):
        return revised
    return format_grounded_answer(tool_result)


def format_grounded_answer(tool_result: Mapping[str, Any]) -> str:
    """Create a deterministic answer directly from tool result rows."""
    columns = list(tool_result.get("columns") or [])
    rows = list(tool_result.get("rows") or [])
    if not rows:
        reason = tool_result.get("reason")
        return str(reason) if reason else "工具未返回数据"

    rendered_rows = []
    for row in rows:
        values = [str(value) for value in row]
        if columns and len(columns) == len(values):
            rendered_rows.append(
                "；".join(
                    f"{column}：{value}"
                    for column, value in zip(columns, values)
                )
            )
        else:
            rendered_rows.append("；".join(values))
    return "\n".join(rendered_rows)


def ground_agent_messages(
    messages: Sequence[Any],
    model_callable: Callable[[str], str],
) -> str:
    """Ground the last AI answer using the last ToolMessage result."""
    final_answer = ""
    tool_result: Mapping[str, Any] | None = None
    question = ""

    for message in messages:
        message_type = _message_value(message, "type")
        content = _message_value(message, "content")
        if message_type == "human" and isinstance(content, str):
            question = content
        elif message_type == "tool" and isinstance(content, str):
            try:
                parsed = json.loads(content)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                tool_result = parsed
        elif message_type == "ai" and isinstance(content, str) and content.strip():
            final_answer = content

    if tool_result is None or not final_answer:
        return final_answer
    return ensure_grounded_answer(
        question,
        tool_result,
        final_answer,
        model_callable,
    )


def _build_repair_prompt(
    question: str,
    tool_result: Mapping[str, Any],
    draft_answer: str,
    grounding_values: Sequence[str],
) -> str:
    return f"""请重写最终回答，必须满足：
1. 保留工具结果中的原始英文枚举值，不得翻译或替换。
2. 不得修改工具返回的数字。
3. 不添加工具结果中没有的事实。
4. 只输出一条简洁中文回答。

用户问题：
{question}

工具结果 JSON：
{json.dumps(dict(tool_result), ensure_ascii=False, indent=2)}

必须原样保留的值：
{json.dumps(list(grounding_values), ensure_ascii=False)}

当前回答：
{draft_answer}
"""


def _message_value(message: Any, key: str) -> Any:
    if isinstance(message, Mapping):
        return message.get(key)
    return getattr(message, key, None)


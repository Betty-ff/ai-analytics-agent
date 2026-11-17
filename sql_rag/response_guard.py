"""Ground final Agent answers in original string values returned by tools."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any


_RAG_SOURCE_DISPLAY_NAMES = {
    "metric_dictionary": "指标字典",
    "analysis_report": "分析报告",
    "schema_card": "Schema 卡片",
    "data_limitations": "数据限制说明",
}
_SOURCE_HEADER = re.compile(
    r"^\s*(?:\*\*)?"
    r"[^：:\n]{0,20}(?:来源于|来源)"
    r"(?:\*\*)?\s*[：:].*$"
)
_CRITICAL_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")
_CRITICAL_NUMBER = re.compile(
    r"(?<![A-Za-z0-9_.])\d+(?:\.\d+)?(?![A-Za-z0-9_.])"
)
_CLAIM_TERM_STOPWORDS = {
    "ai",
    "api",
    "rag",
    "sql",
    "analysis_report",
    "data_limitations",
    "metric_dictionary",
    "predict_sales",
    "query_ecommerce_database",
    "schema_card",
    "search_metric_knowledge",
    "select",
    "sku",
    "sum",
    "sum_",
    "with",
}
_KNOWN_ENUM_IDENTIFIERS = {
    "ads",
    "cancelled",
    "completed",
    "organic",
    "paid",
    "referral",
    "refunded",
    "social",
}
_DOMAIN_ACRONYMS = {
    "AOV",
    "CAC",
    "CTR",
    "GMV",
    "LTV",
    "RFM",
    "ROI",
}
_DOMAIN_SUFFIXES = {
    "cn",
    "co",
    "com",
    "io",
    "net",
    "org",
}
_UNUSABLE_RAG_STATUSES = {
    "error",
    "insufficient_knowledge",
    "no_results",
}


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


def format_rag_sources(tool_result: Mapping[str, Any]) -> str:
    """Format RAG citations with human-readable and auditable names."""
    return _format_rag_citations([tool_result])


def append_rag_sources(
    answer: str,
    tool_results: Sequence[Mapping[str, Any]],
) -> str:
    """Replace model-written sources with authoritative Tool citations."""
    usable_results = [
        tool_result
        for tool_result in tool_results
        if _is_usable_rag_result(tool_result)
    ]
    citations_block = _format_rag_citations(usable_results)
    if not citations_block:
        return answer

    body = _strip_trailing_source_block(answer).rstrip()
    if not body:
        return citations_block
    return f"{body}\n\n{citations_block}"


def ground_agent_messages(
    messages: Sequence[Any],
    model_callable: Callable[[str], str],
    rag_tool_results: Sequence[Mapping[str, Any]] | None = None,
) -> str:
    """Ground the last AI answer using the last ToolMessage result."""
    final_answer = ""
    tool_result: Mapping[str, Any] | None = None
    extra_rag_tool_results = list(rag_tool_results or [])
    message_rag_tool_results: list[Mapping[str, Any]] = []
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
                if isinstance(parsed.get("results"), list):
                    message_rag_tool_results.append(parsed)
        elif message_type == "ai" and isinstance(content, str) and content.strip():
            final_answer = content

    if not final_answer:
        return final_answer
    all_rag_tool_results = [
        *extra_rag_tool_results,
        *message_rag_tool_results,
    ]
    if all_rag_tool_results:
        claim_support = validate_rag_claim_support(
            final_answer,
            all_rag_tool_results,
        )
        if not claim_support["supported"]:
            return _format_unsupported_claim_answer(
                claim_support["unsupported_terms"]
            )
    if tool_result is None:
        return append_rag_sources(final_answer, all_rag_tool_results)
    grounded_answer = ensure_grounded_answer(
        question,
        tool_result,
        final_answer,
        model_callable,
    )
    return append_rag_sources(
        grounded_answer,
        all_rag_tool_results,
    )


def validate_rag_claim_support(
    answer: str,
    tool_results: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Check machine-readable answer terms against retrieved evidence."""
    body = _strip_trailing_source_block(answer or "")
    critical_terms = _extract_critical_terms(body)
    if not critical_terms:
        return {
            "supported": True,
            "checked_terms": [],
            "unsupported_terms": [],
        }

    evidence_text = "\n".join(
        f"{result.get('section', '')}\n{result.get('text', '')}"
        for tool_result in tool_results
        if _is_usable_rag_result(tool_result)
        for result in tool_result.get("results") or []
        if isinstance(result, Mapping)
    )
    unsupported_terms = [
        term
        for term in critical_terms
        if not _contains_term(evidence_text, term)
    ]
    return {
        "supported": not unsupported_terms,
        "checked_terms": critical_terms,
        "unsupported_terms": unsupported_terms,
    }


def _format_rag_citations(
    tool_results: Sequence[Mapping[str, Any]],
) -> str:
    citations = _collect_rag_citations(tool_results)
    if not citations:
        return ""

    lines = ["来源："]
    for source, section in citations:
        display_name = _RAG_SOURCE_DISPLAY_NAMES.get(source)
        if display_name and display_name != source:
            source_label = f"{display_name}（{source}）"
        else:
            source_label = source
        lines.append(f"- {source_label} / {section}")
    return "\n".join(lines)


def _collect_rag_citations(
    tool_results: Sequence[Mapping[str, Any]],
) -> list[tuple[str, str]]:
    citations: list[tuple[str, str]] = []
    for tool_result in tool_results:
        if not _is_usable_rag_result(tool_result):
            continue
        for result in tool_result.get("results") or []:
            if not isinstance(result, Mapping):
                continue
            source = str(result.get("source", "")).strip()
            section = str(result.get("section", "")).strip()
            citation = (source, section)
            if source and section and citation not in citations:
                citations.append(citation)
    return citations


def _is_usable_rag_result(tool_result: Mapping[str, Any]) -> bool:
    if not isinstance(tool_result.get("results"), list):
        return False
    status = str(tool_result.get("status", "ok")).strip()
    return status not in _UNUSABLE_RAG_STATUSES


def _extract_critical_terms(answer: str) -> list[str]:
    terms: list[str] = []
    for match in _CRITICAL_IDENTIFIER.finditer(answer):
        value = match.group(0)
        if not _is_critical_identifier(value):
            continue
        if value not in terms:
            terms.append(value)
    if any(marker in answer for marker in ("假设", "例如", "示例")):
        return terms
    for match in _CRITICAL_NUMBER.finditer(answer):
        value = match.group(0)
        if len(value) < 3 and "." not in value:
            continue
        if value not in terms:
            terms.append(value)
    return terms


def _is_critical_identifier(value: str) -> bool:
    if len(value) < 2:
        return False
    if value.endswith("_"):
        return False
    folded = value.casefold()
    if folded in _CLAIM_TERM_STOPWORDS:
        return False
    if folded in _KNOWN_ENUM_IDENTIFIERS:
        return True
    if "." in value and value.rsplit(".", 1)[-1].casefold() in (
        _DOMAIN_SUFFIXES
    ):
        return False
    if "_" in value or "." in value:
        return True
    return value in _DOMAIN_ACRONYMS


def _contains_term(text: str, term: str) -> bool:
    if _CRITICAL_NUMBER.fullmatch(term):
        return bool(
            re.search(rf"(?<!\d){re.escape(term)}(?!\d)", text)
        )
    return bool(
        re.search(
            rf"(?<![A-Za-z0-9_]){re.escape(term)}"
            rf"(?![A-Za-z0-9_.])",
            text,
            flags=re.IGNORECASE,
        )
    )


def _format_unsupported_claim_answer(
    unsupported_terms: Sequence[str],
) -> str:
    terms = "、".join(f"`{term}`" for term in unsupported_terms)
    return (
        "当前知识片段不足以支持回答中的这些关键内容："
        f"{terms}。无法据此给出确定结论。"
    )


def _strip_trailing_source_block(answer: str) -> str:
    stripped_answer = answer.rstrip()
    while True:
        lines = stripped_answer.splitlines()
        found_source_block = False
        for index in range(len(lines) - 1, -1, -1):
            if not _SOURCE_HEADER.match(lines[index]):
                continue
            trailing_lines = lines[index + 1 :]
            if all(
                not line.strip() or line.lstrip().startswith(("-", "*"))
                for line in trailing_lines
            ):
                stripped_answer = "\n".join(lines[:index]).rstrip()
                found_source_block = True
            break
        if not found_source_block:
            return stripped_answer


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


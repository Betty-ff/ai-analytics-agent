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
# 千分位分隔符：只认「数字, 三位数字」这种真正的分组，避免把「5,000 行，共 3 个」
# 里的分隔逗号也吃掉。比较前统一去掉，防止 519,412.01 被拆成 519 / 412.01。
_THOUSANDS_SEPARATOR = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")


def _strip_thousands(text: str) -> str:
    """去掉数字里的千分位逗号，便于按数值比较。"""
    if not text:
        return text
    previous = None
    while previous != text:
        previous = text
        text = _THOUSANDS_SEPARATOR.sub("", text)
    return text
_CLAIM_TERM_STOPWORDS = {
    "ai",
    "api",
    "rag",
    "sql",
    "analysis_report",
    "baseline_metrics",
    "data_limitations",
    "metric_dictionary",
    "metric_layer",
    "predict_sales",
    "query_ecommerce_database",
    "schema_card",
    "search_metric_knowledge",
    "select",
    "semantic_layer",
    "sku",
    "sum",
    "sum_",
    "text_to_sql",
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
    "GMV",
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


def database_evidence_text(tool_result: Mapping[str, Any] | None) -> str:
    """把数据库查询结果的可信内容拼成 evidence 文本。

    ``query_ecommerce_database`` 返回的结果（含 ``rows``）经过了只读 SQL 护栏，
    是可信证据。回答中引用这些数值、metric_id、枚举值不应被当作「无证据幻觉」。
    返回空串表示 ``tool_result`` 不是数据库结果（无 ``rows``）。
    """
    if not isinstance(tool_result, Mapping):
        return ""
    rows = tool_result.get("rows")
    if not isinstance(rows, list) or not rows:
        return ""

    parts: list[str] = []
    for row in rows:
        for cell in row:
            if isinstance(cell, str) and cell.strip():
                parts.append(cell.strip())
            elif isinstance(cell, (int, float)):
                parts.append(str(cell))
    for key in ("metric_id", "metric_name", "source"):
        value = tool_result.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value.strip())

    # 占比派生：单数值列的分组统计（如「各原因退货数」）中，Agent 常计算
    # 各数值占总和的比例（如 47/194=24.2%）。把这些占比也纳入证据，
    # 使基于真实 counts 的占比计算不被误判为幻觉。
    try:
        numeric_rows = [
            [c for c in row if isinstance(c, (int, float))]
            for row in rows
        ]
        if numeric_rows and all(len(nums) == 1 for nums in numeric_rows):
            values = [float(nums[0]) for nums in numeric_rows]
            total = sum(values)
            if total > 0 and len(values) > 1:
                for value in values:
                    parts.append(str(round(value / total * 100, 1)))
    except (TypeError, ValueError):
        pass

    return "\n".join(parts)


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
    trusted_context: str = "",
) -> str:
    """Ground the last AI answer using the last ToolMessage result.

    ``trusted_context`` 是可信任的上下文文本（如 SYSTEM_PROMPT 内置的基线锚点）。
    其中的数字/术语在回答中被引用时不应被当作「无证据幻觉」，只有编造
    基线外的数字才需要被拦截。
    """
    final_answer = ""
    tool_result: Mapping[str, Any] | None = None
    extra_rag_tool_results = list(rag_tool_results or [])
    message_rag_tool_results: list[Mapping[str, Any]] = []
    message_db_tool_results: list[Mapping[str, Any]] = []
    plain_tool_texts: list[str] = []
    question = ""

    for message in messages:
        message_type = _message_value(message, "type")
        content = _message_value(message, "content")
        if message_type == "human" and isinstance(content, str):
            question = content
        elif message_type == "tool" and isinstance(content, str):
            if content.strip():
                # 诊断类工具（diagnose_gmv 等）返回的是排版好的 markdown 而不是
                # JSON rows，这些文本同样是工具的原始输出，必须计入证据，否则
                # 回答里引用它们给出的数值会被误判成幻觉。
                plain_tool_texts.append(content[:20000])
            try:
                parsed = json.loads(content)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                tool_result = parsed
                if isinstance(parsed.get("results"), list):
                    message_rag_tool_results.append(parsed)
                elif isinstance(parsed.get("rows"), list):
                    message_db_tool_results.append(parsed)
        elif message_type == "ai" and isinstance(content, str) and content.strip():
            final_answer = content

    if not final_answer:
        return final_answer
    all_rag_tool_results = [
        *extra_rag_tool_results,
        *message_rag_tool_results,
    ]
    if all_rag_tool_results:
        db_evidence = "\n".join(
            database_evidence_text(result)
            for result in message_db_tool_results
        )
        extra_evidence = "\n".join(
            part
            for part in (db_evidence, "\n".join(plain_tool_texts), trusted_context)
            if part
        )
        claim_support = validate_rag_claim_support(
            final_answer,
            all_rag_tool_results,
            extra_evidence=extra_evidence,
            check_numbers=not message_db_tool_results,
        )
        if not claim_support["supported"]:
            evidence_sections = [
                result.get("section", "")
                for tool_result_item in all_rag_tool_results
                if _is_usable_rag_result(tool_result_item)
                for result in (tool_result_item.get("results") or [])
                if isinstance(result, Mapping)
            ]
            return _format_unsupported_claim_answer(
                claim_support["unsupported_terms"],
                evidence_sections=evidence_sections,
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
    extra_evidence: str = "",
    check_numbers: bool = True,
) -> dict[str, Any]:
    """Check machine-readable answer terms against retrieved evidence.

    ``extra_evidence`` 用于传入数据库查询结果的可信内容（见
    :func:`database_evidence_text`），使数据库查出的数值不被误判为幻觉。

    ``check_numbers=False`` 时跳过数字验证、只验证标识符——用于「数据类回答」
    （Agent 基于 ``query_ecommerce_database`` 查询结果作答），因为数据库数值
    与 Agent 基于它们的派生计算（占比、跨查询对比）都是可信的，不应逐字比对。
    """
    body = _strip_trailing_source_block(answer or "")
    critical_terms = _extract_critical_terms(body, check_numbers=check_numbers)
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
    if extra_evidence:
        evidence_text = f"{evidence_text}\n{extra_evidence}"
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


def _extract_critical_terms(answer: str, check_numbers: bool = True) -> list[str]:
    terms: list[str] = []
    for match in _CRITICAL_IDENTIFIER.finditer(answer):
        value = match.group(0)
        if not _is_critical_identifier(value):
            continue
        if value not in terms:
            terms.append(value)
    if not check_numbers:
        return terms
    if any(marker in answer for marker in ("假设", "例如", "示例")):
        return terms
    normalized = _strip_thousands(answer)
    for match in _CRITICAL_NUMBER.finditer(normalized):
        value = match.group(0)
        if len(value) < 3 and "." not in value:
            continue
        # 跳过带「万/亿」单位的换算数字（如「994.34 万」）：它是辅助换算，
        # 精确值通常在别处给出，不应作为需要证据支持的独立事实。
        cursor = match.end()
        while cursor < len(normalized) and normalized[cursor] in (" ", "\u3000"):
            cursor += 1
        if cursor < len(normalized) and normalized[cursor] in ("万", "亿"):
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
    # 已知枚举值（completed/paid/organic 等）是全局合法业务概念，不是需要
    # 证据支持的事实，不应作为 critical term——否则「有效订单=completed+paid」
    # 这类跨查询引用会被误判为幻觉。枚举值背后的数值仍由数字验证兜底。
    if folded in _KNOWN_ENUM_IDENTIFIERS:
        return False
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
            re.search(rf"(?<!\d){re.escape(term)}(?!\d)", _strip_thousands(text or ""))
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
    evidence_sections: Sequence[str] = (),
) -> str:
    unique_terms = list(dict.fromkeys(unsupported_terms))
    shown = unique_terms[:4]
    terms_text = "、".join(f"「{term}」" for term in shown)
    if len(unique_terms) > len(shown):
        terms_text += f" 等 {len(unique_terms)} 项"
    sources = [section for section in dict.fromkeys(evidence_sections) if section]
    source_text = "、".join(sources) if sources else "知识片段"
    return (
        f"这个回答里有 {terms_text} 无法核实：本次检索到的「{source_text}」"
        f"和工具查询结果里都没有它们，当前知识片段不足以支持这些关键内容。\n\n"
        "**原因**：我只依据检索到的资料作答，资料里没有的数字、字段或结论，"
        "不能替你说成确定结果——这次就是卡在这一点上。\n\n"
        "**可以这样继续**：\n"
        "- 指定指标和时间范围（例如「2025 年 10 月的 GMV 和环比」），我直接查库后再回答；\n"
        "- 或者先让我查一次数据库，再基于查询结果组织答案。"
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


"""LangChain tool for metric and data-limit knowledge retrieval."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence

from langchain_core.tools import StructuredTool

from .knowledge_base import (
    KnowledgeBase,
    SearchResult,
    _text_features,
)


_IDENTIFIER_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")
_GENERIC_IDENTIFIERS = {"sku"}
_INSUFFICIENT_EVIDENCE_STATUSES = {
    "no_results",
    "insufficient_knowledge",
    "error",
}


def assess_evidence(
    question: str,
    results: Sequence[SearchResult],
    *,
    minimum_score: float = 0.25,
    sufficient_score: float = 0.50,
) -> dict:
    """Assess whether retrieved chunks are sufficient for answering."""
    if not results:
        return {
            "status": "no_results",
            "reason": "没有检索到相关知识片段",
            "top_score": 0.0,
            "query_coverage": 0.0,
            "matched_identifiers": [],
            "missing_identifiers": [],
        }

    top_result = results[0]
    evidence_text = "\n".join(
        f"{result.section}\n{result.text}" for result in results
    ).casefold()
    identifiers = _extract_identifiers(question)
    matched_identifiers = [
        identifier
        for identifier in identifiers
        if _identifier_is_supported(identifier, evidence_text)
    ]
    missing_identifiers = [
        identifier
        for identifier in identifiers
        if identifier not in matched_identifiers
    ]
    query_coverage = _query_coverage(question, results)
    top_score = float(top_result.score)
    source_priority = max(
        float(result.score_components.get("source_priority", 0.0))
        for result in results
    )

    if missing_identifiers:
        return {
            "status": "insufficient_knowledge",
            "reason": (
                "证据缺少问题中的关键标识符："
                + "、".join(missing_identifiers)
            ),
            "top_score": top_score,
            "query_coverage": query_coverage,
            "matched_identifiers": matched_identifiers,
            "missing_identifiers": missing_identifiers,
        }

    if source_priority >= 0.8:
        return {
            "status": "ok",
            "reason": "高优先级知识来源覆盖了问题意图",
            "top_score": top_score,
            "query_coverage": query_coverage,
            "matched_identifiers": matched_identifiers,
            "missing_identifiers": [],
        }

    if top_score < minimum_score or query_coverage < 0.12:
        return {
            "status": "insufficient_knowledge",
            "reason": "最高相关度和问题覆盖率都偏低",
            "top_score": top_score,
            "query_coverage": query_coverage,
            "matched_identifiers": matched_identifiers,
            "missing_identifiers": [],
        }

    if top_score < sufficient_score or query_coverage < 0.20:
        return {
            "status": "weak_evidence",
            "reason": "仅找到部分相关证据，关键条件可能不完整",
            "top_score": top_score,
            "query_coverage": query_coverage,
            "matched_identifiers": matched_identifiers,
            "missing_identifiers": [],
        }

    return {
        "status": "ok",
        "reason": "检索证据达到最低充分性要求",
        "top_score": top_score,
        "query_coverage": query_coverage,
        "matched_identifiers": matched_identifiers,
        "missing_identifiers": [],
    }


def is_insufficient_evidence(tool_result: dict | None) -> bool:
    """Return whether a RAG result requires a deterministic refusal."""
    return bool(
        tool_result
        and tool_result.get("status") in _INSUFFICIENT_EVIDENCE_STATUSES
    )


def format_insufficient_evidence_answer(tool_result: dict | None) -> str:
    """Create a controlled answer when RAG evidence is insufficient."""
    reason = ""
    if isinstance(tool_result, dict):
        reason = str(tool_result.get("reason") or "").strip()
    detail = f"原因：{reason}。" if reason else ""
    return (
        "当前知识不足，无法可靠回答该问题。"
        f"{detail}请补充相关业务资料、字段定义或口径说明后再试。"
    )


def create_knowledge_search_tool(
    knowledge_base: KnowledgeBase,
    *,
    top_k: int = 3,
) -> StructuredTool:
    """Create a tool that returns cited knowledge chunks."""

    def search_metric_knowledge(question: str) -> str:
        results = knowledge_base.search(question, top_k=top_k)
        assessment = assess_evidence(question, results)
        payload = {
            "status": assessment["status"],
            "query": question,
            "reason": assessment["reason"],
            "evidence": {
                "top_score": assessment["top_score"],
                "query_coverage": assessment["query_coverage"],
                "matched_identifiers": assessment[
                    "matched_identifiers"
                ],
                "missing_identifiers": assessment[
                    "missing_identifiers"
                ],
            },
            "results": [
                {
                    "source": result.source,
                    "section": result.section,
                    "text": result.text,
                    "score": result.score,
                    "score_components": dict(
                        result.score_components
                    ),
                }
                for result in results
            ],
        }
        return json.dumps(payload, ensure_ascii=False)

    return StructuredTool.from_function(
        func=search_metric_knowledge,
        name="search_metric_knowledge",
        description=(
            "检索指标定义、Schema 说明、分析报告和数据限制。"
            "适用于“指标是什么意思”“怎么计算”“为什么不能这样算”"
            "“数据有哪些限制”等问题。返回内容必须保留文件和章节来源。"
            "question 参数必须是用户原始中文问题。"
        ),
    )


def _extract_identifiers(text: str) -> list[str]:
    identifiers: list[str] = []
    for match in _IDENTIFIER_PATTERN.finditer(text or ""):
        value = match.group(0)
        folded = value.casefold()
        if (
            len(value) < 2
            or folded in _GENERIC_IDENTIFIERS
            or folded in {
                identifier.casefold() for identifier in identifiers
            }
        ):
            continue
        identifiers.append(value)
    return identifiers


def _identifier_is_supported(
    identifier: str,
    evidence_text: str,
) -> bool:
    folded_identifier = identifier.casefold()
    if folded_identifier in evidence_text:
        return True
    if "." not in folded_identifier:
        return False
    qualifier, field = folded_identifier.rsplit(".", 1)
    return bool(
        qualifier in evidence_text
        and re.search(
            rf"(?<![A-Za-z0-9_]){re.escape(field)}"
            rf"(?![A-Za-z0-9_])",
            evidence_text,
        )
    )


def _query_coverage(
    question: str,
    results: Sequence[SearchResult],
) -> float:
    query_features = _text_features(question)
    if not query_features:
        return 0.0
    evidence_features: set[str] = set()
    for result in results:
        evidence_features.update(
            _text_features(f"{result.section}\n{result.text}")
        )
    return len(query_features & evidence_features) / len(query_features)


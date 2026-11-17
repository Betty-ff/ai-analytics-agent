"""LangChain tool for metric and data-limit knowledge retrieval."""

from __future__ import annotations

import json
from collections.abc import Sequence

from langchain_core.tools import StructuredTool

from .knowledge_base import (
    KnowledgeBase,
    SearchResult,
)
from .evidence_verifier import verify_evidence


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
    llm=None,
) -> dict:
    """Assess whether retrieved chunks are sufficient for answering."""
    return verify_evidence(
        question,
        results,
        llm=llm,
        minimum_score=minimum_score,
        sufficient_score=sufficient_score,
    )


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
    top_k: int = 5,
    verifier_model=None,
) -> StructuredTool:
    """Create a tool that returns cited knowledge chunks."""

    def search_metric_knowledge(question: str) -> str:
        results = knowledge_base.search(question, top_k=top_k)
        assessment = assess_evidence(
            question,
            results,
            llm=verifier_model,
        )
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
                "source_priority": assessment.get(
                    "source_priority",
                    0.0,
                ),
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


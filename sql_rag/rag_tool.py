"""LangChain tool for metric and data-limit knowledge retrieval."""

from __future__ import annotations

import json

from langchain_core.tools import StructuredTool

from .knowledge_base import KnowledgeBase


def create_knowledge_search_tool(
    knowledge_base: KnowledgeBase,
    *,
    top_k: int = 3,
) -> StructuredTool:
    """Create a tool that returns cited knowledge chunks."""

    def search_metric_knowledge(question: str) -> str:
        results = knowledge_base.search(question, top_k=top_k)
        payload = {
            "status": "ok" if results else "no_results",
            "query": question,
            "results": [
                {
                    "source": result.source,
                    "section": result.section,
                    "text": result.text,
                    "score": result.score,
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


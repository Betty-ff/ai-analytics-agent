"""Local LLM reranking for a small hybrid-retrieval candidate set."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from typing import Any

from .knowledge_base import SearchResult


DEFAULT_CANDIDATE_LIMIT = 12


class LocalLLMReranker:
    """Reorder hybrid candidates without introducing new evidence."""

    def __init__(
        self,
        model: Callable[[str], str],
        *,
        candidate_limit: int = DEFAULT_CANDIDATE_LIMIT,
        protect_top_n: int | None = None,
    ):
        if candidate_limit < 1:
            raise ValueError("candidate_limit 必须大于 0")
        self.model = model
        self.candidate_limit = candidate_limit
        self.protect_top_n = (
            None
            if protect_top_n is None
            else max(0, protect_top_n)
        )
        self.last_error = ""

    def rerank(
        self,
        query: str,
        results: Sequence[SearchResult],
        *,
        top_n: int,
    ) -> list[SearchResult]:
        ordered = list(results)
        if len(ordered) <= 1 or top_n < 1:
            return ordered

        candidate_count = min(self.candidate_limit, len(ordered))
        candidates = ordered[:candidate_count]
        prompt = _build_rerank_prompt(query, candidates, top_n)
        try:
            payload = json.loads(_strip_json_fence(self.model(prompt)))
            ranking = payload.get("ranking")
            if not isinstance(ranking, list):
                raise ValueError("ranking 必须是数组")
            selected_indices: list[int] = []
            for value in ranking:
                if not isinstance(value, int):
                    continue
                if value < 1 or value > candidate_count:
                    continue
                if value in selected_indices:
                    continue
                selected_indices.append(value)
            if not selected_indices:
                raise ValueError("ranking 没有有效候选")
        except Exception as exc:
            self.last_error = f"llm_rerank_error:{type(exc).__name__}"
            return ordered

        protected_count = (
            self.protect_top_n
            if self.protect_top_n is not None
            else (2 if top_n >= 5 else 1)
        )
        protected = ordered[: min(protected_count, top_n)]
        protected_keys = {
            (result.source, result.section) for result in protected
        }
        selected_limit = max(
            1,
            min(
                top_n - len(protected),
                len(selected_indices),
            ),
        )
        promoted = [
            _with_rerank_rank(candidates[index - 1], rank)
            for rank, index in enumerate(
                selected_indices[:selected_limit],
                1,
            )
            if (candidates[index - 1].source, candidates[index - 1].section)
            not in protected_keys
        ]
        selected_keys = {
            (result.source, result.section)
            for result in [*protected, *promoted]
        }
        remaining = [
            result
            for result in ordered
            if (result.source, result.section) not in selected_keys
        ]
        self.last_error = ""
        return [*protected, *promoted, *remaining]


def _build_rerank_prompt(
    query: str,
    results: Sequence[SearchResult],
    top_n: int,
) -> str:
    options = "\n\n".join(
        (
            f"{index}. [{result.source}] {result.section}\n"
            f"{result.text[:320]}"
        )
        for index, result in enumerate(results, 1)
    )
    return f"""你是 RAG 检索重排器。
根据用户问题，从候选知识片段中选择最能直接回答问题的片段。
优先选择定义、计算口径、字段说明、数据限制或明确约束。
不要因为主题相近就选择无关片段，也不要补充候选之外的事实。

判断顺序：
1. 先识别问题直接点名的指标、字段、表名和业务概念。
2. 优先选择 section 或正文明确解释这些名称的候选。
3. 再选择说明它们与其他概念差异、限制或使用边界的候选。
4. 只讨论相邻概念、上下文背景或宽泛统计的候选必须排在后面。
5. 问题描述“A 除以 B”或分子分母时，优先选择被定义的比例指标，
   不要把分子、分母或单列计数当作目标指标。
6. 问题点名某个表、字段或指标时，同名表或字段的专用说明应优先于
   通用规则、其他候选表或相邻业务概念。

只输出严格 JSON：
{{"ranking":[1,2,3]}}

要求：
1. 最多选择 {max(1, top_n)} 项。
2. 数字必须来自候选编号，不得重复或越界。
3. 第一项必须是最直接影响回答的证据。

用户问题：
{json.dumps(query, ensure_ascii=False)}

候选：
{options}
"""


def _with_rerank_rank(
    result: SearchResult,
    rank: int,
) -> SearchResult:
    components = dict(result.score_components)
    components["llm_rerank_rank"] = rank
    return SearchResult(
        source=result.source,
        section=result.section,
        text=result.text,
        score=result.score,
        score_components=components,
    )


def _strip_json_fence(text: Any) -> str:
    stripped = str(text or "").strip()
    match = re.fullmatch(
        r"```(?:json)?\s*(.*?)\s*```",
        stripped,
        flags=re.IGNORECASE | re.DOTALL,
    )
    return match.group(1).strip() if match else stripped


def create_llm_reranker(
    *,
    mode: str | None = None,
    model: Callable[[str], str] | None = None,
):
    """Create the configured local reranker, or disable it explicitly."""
    from app.config import HYBRID_RERANKER_MODE

    active_mode = (mode or HYBRID_RERANKER_MODE).strip().lower()
    if active_mode == "none":
        return None
    if active_mode != "llm":
        return None
    if model is None:
        from .ollama_model import create_ollama_model_callable

        model = create_ollama_model_callable(
            temperature=0.0,
            num_predict=256,
        )
    return LocalLLMReranker(model)

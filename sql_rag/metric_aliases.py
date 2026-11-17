"""Deterministic metric-alias selection for metric definition questions."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any


_DEFINITION_MARKERS = (
    "定义",
    "口径",
    "含义",
    "怎么算",
    "如何算",
    "如何计算",
    "计算",
    "计算公式",
    "公式",
    "分子",
    "分母",
    "哪个字段",
    "字段是什么",
    "状态过滤",
    "条件是什么",
    "是什么",
    "哪个指标",
    "指标是什么",
)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", (text or "").casefold())


def is_metric_definition_question(question: str) -> bool:
    """Return whether the question asks for a metric definition."""
    normalized = _normalize(question)
    return bool(
        normalized
        and any(marker in normalized for marker in _DEFINITION_MARKERS)
    )


def select_metric_alias(
    question: str,
    aliases: Sequence[Mapping[str, Any]],
) -> Mapping[str, Any] | None:
    """Select the most specific non-ambiguous metric alias."""
    normalized = _normalize(question)
    if not normalized:
        return None

    scored: list[
        tuple[int, int, int, int, Mapping[str, Any]]
    ] = []
    for index, metric in enumerate(aliases):
        matched = [
            str(alias)
            for alias in metric.get("aliases", [])
            if _normalize(str(alias)) in normalized
        ]
        if not matched:
            continue
        priority = int(metric.get("priority", 50))
        longest = max(len(_normalize(alias)) for alias in matched)
        total = sum(len(_normalize(alias)) for alias in matched)
        scored.append((priority, longest, total, index, metric))

    if not scored:
        return None

    scored.sort(
        key=lambda item: (item[0], item[1], item[2], -item[3]),
        reverse=True,
    )
    if len(scored) > 1 and scored[0][:3] == scored[1][:3]:
        return None
    return scored[0][4]

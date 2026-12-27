"""LLM-based knowledge intent classification with a strict label allowlist."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass


VALID_INTENTS = (
    "data_limitation",
    "schema_constraint",
    "none",
)


@dataclass(frozen=True)
class HybridIntentSelection:
    intent: str
    source: str
    semantic_invoked: bool


def build_semantic_intent_prompt(question: str) -> str:
    """Build a strict intent-classification prompt."""
    return f"""你是电商数据 Agent 的知识意图分类器。

请判断用户问题是否需要先检索指标知识库，选择以下标签之一：

1. data_limitation
表示问题涉及数据可信边界、合成/模拟数据、库存缺失、历史成本、
历史属性、当前字段能否代表过去事实等。

2. schema_constraint
表示问题涉及表粒度、订单明细唯一性、退货与订单行对应、
订单级字段复制到明细后的重复计算、当前标价与成交价格差异等。

3. none
表示普通指标公式、金额查询、排序、分组统计或一般业务问题，
不需要因为数据限制或 Schema 约束而强制预取知识。

不要回答用户业务问题，不要生成 SQL，不要解释。
只输出 JSON 对象：{{"intent": "<data_limitation|schema_constraint|none>"}}

用户问题 JSON：
{json.dumps(question, ensure_ascii=False)}
"""


def parse_semantic_intent_output(model_output: str) -> str:
    """Parse and validate a semantic intent label."""
    if not isinstance(model_output, str) or not model_output.strip():
        return "none"

    text = model_output.strip()
    if text.startswith("```"):
        text = re.sub(
            r"^```(?:json)?\s*|\s*```$",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = None

    if isinstance(parsed, dict):
        raw_intent = parsed.get("intent")
        if isinstance(raw_intent, str):
            intent = raw_intent.strip().casefold()
        else:
            intent = ""
    else:
        intent = text.strip().strip("\"'").casefold()

    return intent if intent in VALID_INTENTS else "none"


def classify_semantic_intent(
    question: str,
    model_callable: Callable[[str], str],
) -> str:
    """Ask a model for one validated knowledge intent label."""
    if not isinstance(question, str) or not question.strip():
        return "none"

    try:
        output = model_callable(build_semantic_intent_prompt(question))
    except Exception:
        return "none"
    return parse_semantic_intent_output(output)


def select_hybrid_intent(
    manual_intent: str,
    semantic_intent: str,
) -> HybridIntentSelection:
    """Prefer fast manual routing and use semantic routing as fallback."""
    normalized_manual = (
        manual_intent
        if manual_intent in VALID_INTENTS
        else "none"
    )
    if normalized_manual != "none":
        return HybridIntentSelection(
            intent=normalized_manual,
            source="manual",
            semantic_invoked=False,
        )

    normalized_semantic = (
        semantic_intent
        if semantic_intent in VALID_INTENTS
        else "none"
    )
    return HybridIntentSelection(
        intent=normalized_semantic,
        source="semantic",
        semantic_invoked=True,
    )

"""LLM-as-a-Judge：按三维 Rubrics 评估回答质量（无参考评估）。

借鉴 olist-agent 的 judge 设计，适配本项目：模型通过可注入的
``model_callable`` 调用（与 metric_router / text_to_sql 一致），便于单测。
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any


class JudgeError(ValueError):
    """Raised when the judge model returns an unusable score."""


_SCORE_KEYS = ("correctness", "completeness", "insight")


RUBRICS = """评分维度（每维度 1-5 分）：
1. correctness 正确性：回答中的数值/事实是否准确、口径是否与业务定义一致（如 GMV=Σ(quantity×unit_price−discount_amount)，有效订单=completed/paid）。
2. completeness 完整性：是否完整回答了问题的所有部分（如问 Top5 是否给出 5 个，问多个指标是否逐一回答）。
3. insight 洞察：是否提供业务解读（对比整体基线判断异常、指出值得注意的发现、给出建议），而非只罗列数字。
评分要求：独立评估，不与其他题目比较；1=完全错误/缺失，3=基本正确但无亮点，5=准确且洞察深刻。
抗偏条款：评分只依据事实准确性与洞察质量——不因回答长度、措辞华丽、结构美观加分，不因简洁扣分。"""


JUDGE_PROMPT = """你是严谨的数据分析评测官。请按评分标准评估 AI 数据分析助手对用户问题的回答质量。

用户问题：{question}

AI 回答：
{answer}

{RUBRICS}

输出 JSON：{{"correctness": 1-5, "completeness": 1-5, "insight": 1-5, "reasoning": "一句话评分依据"}}"""


def parse_judge_output(model_output: str) -> dict[str, Any]:
    """Parse the judge model's output into a validated score dict."""
    if not isinstance(model_output, str) or not model_output.strip():
        raise JudgeError("评分输出不能为空")

    text = model_output.strip()
    if text.startswith("```"):
        text = re.sub(
            r"^```(?:json)?\s*|\s*```$",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()

    # 允许评分对象前后有少量解释文字，提取第一个 JSON 对象
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if match:
        text = match.group(0)

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise JudgeError(f"评分输出不是合法 JSON: {exc}") from exc

    if not isinstance(parsed, dict):
        raise JudgeError("评分输出必须是 JSON 对象")

    score: dict[str, Any] = {}
    for key in _SCORE_KEYS:
        raw = parsed.get(key)
        if not isinstance(raw, (int, float)) or isinstance(raw, bool):
            raise JudgeError(f"评分缺少有效的 {key}（应为 1-5 的数值）")
        value = int(raw)
        if value < 1 or value > 5:
            raise JudgeError(f"{key} 评分越界: {value}（应为 1-5）")
        score[key] = value
    score["reasoning"] = str(parsed.get("reasoning", "")).strip()
    return score


def judge_answer(
    question: str,
    answer: str,
    model_callable: Callable[[str], str],
    *,
    double: bool = False,
    second_callable: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    """Evaluate one question-answer pair on three Rubric dimensions.

    ``double=True`` 时用两个 callable（建议 temperature 0.0 与 0.3）各评一次，
    对三个维度取均值，降低单次 LLM 评分的随机波动。``second_callable`` 缺省
    时复用 ``model_callable``（两次相同温度，均值仅平滑）。
    """
    if not isinstance(question, str) or not question.strip():
        raise JudgeError("用户问题不能为空")
    if not isinstance(answer, str) or not answer.strip():
        raise JudgeError("回答不能为空")
    if not callable(model_callable):
        raise JudgeError("model_callable 必须可调用")

    def _single(call: Callable[[str], str]) -> dict[str, Any]:
        prompt = JUDGE_PROMPT.format(
            question=question,
            answer=answer,
            RUBRICS=RUBRICS,
        )
        return parse_judge_output(call(prompt))

    first = _single(model_callable)
    if not double:
        return first

    second = _single(second_callable if second_callable else model_callable)
    merged = dict(first)
    for key in _SCORE_KEYS:
        merged[key] = round((first[key] + second[key]) / 2, 1)
    return merged

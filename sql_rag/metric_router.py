"""LLM-assisted metric selection with a strict metric-ID allowlist."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from .metrics import execute_metric


class MetricRouterError(ValueError):
    """Raised when the model returns an invalid metric routing result."""


def build_metric_router_prompt(
    question: str,
    metrics: Sequence[Mapping[str, Any]],
) -> str:
    """Build a prompt that asks only for a registered metric ID."""
    catalog = [
        {
            "id": metric.get("id"),
            "name": metric.get("name"),
            "description": metric.get("description"),
            "keywords": metric.get("keywords", []),
        }
        for metric in metrics
    ]
    return f"""你是数据分析指标路由器。

请从指标目录中选择一个最匹配的 metric_id。
不要生成 SQL，不要解释。
只输出 JSON 对象：{{"metric_id": "<id>"}}
如果没有任何指标匹配，只输出：UNSUPPORTED

指标目录 JSON：
{json.dumps(catalog, ensure_ascii=False, indent=2)}

用户问题 JSON：
{json.dumps(question, ensure_ascii=False)}
"""


def parse_metric_router_output(
    model_output: str,
    metrics: Sequence[Mapping[str, Any]],
) -> str | None:
    """Validate a routed metric ID against the registry."""
    if not isinstance(model_output, str) or not model_output.strip():
        raise MetricRouterError("指标路由输出不能为空")

    text = model_output.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
        text = text.strip()

    if text.upper() == "UNSUPPORTED":
        return None

    metric_id: str | None = None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = None

    if isinstance(parsed, dict):
        raw_id = parsed.get("metric_id")
        if isinstance(raw_id, str):
            metric_id = raw_id.strip()
    elif not text.startswith("{"):
        metric_id = text.strip().strip("\"'")

    if not metric_id:
        raise MetricRouterError("指标路由输出缺少 metric_id")

    known_ids = {str(metric.get("id")) for metric in metrics}
    if metric_id not in known_ids:
        raise MetricRouterError(f"未知指标: {metric_id}")
    return metric_id


def route_metric(
    question: str,
    metrics: Sequence[Mapping[str, Any]],
    model_callable: Callable[[str], str],
) -> str | None:
    """Ask the model to select one metric ID."""
    prompt = build_metric_router_prompt(question, metrics)
    output = model_callable(prompt)
    return parse_metric_router_output(output, metrics)


def run_metric_question_with_router(
    question: str,
    metrics: Sequence[Mapping[str, Any]],
    db_path: str | Path,
    model_callable: Callable[[str], str],
    *,
    max_rows: int = 100,
    timeout_seconds: float = 2.0,
) -> dict[str, Any]:
    """Route a question to a metric, then execute trusted SQL."""
    metric_id = route_metric(question, metrics, model_callable)
    if metric_id is None:
        return {
            "status": "unsupported",
            "sql": None,
            "reason": "LLM 未选择任何受控指标",
        }

    metric = next(
        metric for metric in metrics if str(metric.get("id")) == metric_id
    )
    return execute_metric(
        metric,
        db_path,
        max_rows=max_rows,
        timeout_seconds=timeout_seconds,
    )


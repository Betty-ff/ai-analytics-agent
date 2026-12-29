"""LLM-assisted metric selection with a strict metric-ID allowlist."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from .metrics import execute_metric, select_metric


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

重要：目录中的每个指标都是「固定口径」的查询模板，不支持用户额外追加的时间范围、城市、渠道、金额区间等筛选条件。
如果用户问题带有目录中没有任何指标能表达的额外筛选条件（例如问「2020 年的订单数」，但目录只有「全部订单数」），
请输出 UNSUPPORTED，交给下游 Text-to-SQL 处理带条件的查询。

路由规则（务必遵守）：
1. 问题问「最高/最低/最多/最少/哪个…最…」这类**单一排名**结果时，只能选目录里名字带
   「最高/最多/第一」等排名字样、且语义完全对应的 top-N 指标。若目录没有对应的 top-N 指标，
   必须输出 UNSUPPORTED，**不要退而求其次选全局标量指标或「分布」指标**。
   例：「客单价最高的地区」不能选「客单价」（那是全局客单价，不含地区维度）→ UNSUPPORTED。
2. 问题问「各/每个/按…分组/分布」时，选名字带「分布/各」的分组指标；不要用全局标量指标回答。
3. 问题在某标量指标上追加了目录无法表达的分组维度（如「各地区客单价」，目录只有全局「客单价」）→ UNSUPPORTED。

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


_FILTER_SIGNAL_RE = re.compile(
    r"\d{4}\s*年"                      # 2020 年
    r"|\d{1,2}\s*月"                   # 3 月 / 12 月
    r"|最近|去年|今年|上个|上月|本月|上个月"
    r"|大于|超过|不低于|小于|低于|不超过|不少于"
    r"|大于等于|小于等于|之间"
    r"|[<>]=?"
    r"|\d+(?:\.\d+)?\s*(?:元|块|%|件|笔)"
)


def _has_extra_filter(question: str) -> bool:
    """检测问题是否带时间/数值区间等额外筛选条件。

    这类题应交给下游 Text-to-SQL 处理带条件的查询，不启用关键词兜底，
    否则可能用「全部订单数」等固定口径误答带筛选的问题。
    """
    return bool(_FILTER_SIGNAL_RE.search(question or ""))


_RANK_SIGNAL_RE = re.compile(
    r"最高|最低|最多|最少|最大|最小|第一|排名|榜首"
    r"|前\s*[0-9一二三四五六七八九十]+\s*(?:名|位|个|大)"
    r"|第\s*[0-9]+\s*名"
    r"|top",
    re.IGNORECASE,
)

_DIMENSION_SIGNAL_RE = re.compile(
    r"地区|区域|省份|城市|品类|类目|类别|渠道|商品|客户|状态|原因"
    r"|哪个|哪一|哪些|各|每|分别|按月|按地区|按品类|按渠道"
)


def _has_rank_dimension_signal(question: str) -> bool:
    """检测问题是否同时带「排名」和「维度」信号。

    例如「销售额最高的品类」「客单价最高的地区」「哪个品类退货率最高」：
    这类题要么命中目录里 SQL 含 LIMIT 的 top-N 指标，要么交给下游
    Text-to-SQL 做 ``GROUP BY ... ORDER BY ... LIMIT 1``，绝不能用
    全局标量（如「客单价」）或「分布」指标（如「各品类销售」）误答。
    """
    text = question or ""
    return bool(_RANK_SIGNAL_RE.search(text)) and bool(
        _DIMENSION_SIGNAL_RE.search(text)
    )


def _is_rank_metric(
    metrics: Sequence[Mapping[str, Any]], metric_id: str
) -> bool:
    """判断指标是否是 top-N 指标（其 SQL 含 LIMIT）。

    内置 ecommerce 目录里有 ``top_*`` 指标（SQL 以 ``LIMIT 1`` 收尾），
    它们可以安全回答排名+维度问题；宽表目录目前没有 top-N 指标，所以
    排名+维度问题必须交给 Text-to-SQL。
    """
    for metric in metrics:
        if str(metric.get("id")) == metric_id:
            return "LIMIT" in str(metric.get("sql", "")).upper()
    return False


_CN_DIGITS = {
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9,
}


def _cn_numeral_to_int(token: str) -> int | None:
    """把常见中文数字转 int（支持 1~99，如「十」「十五」「二十三」）。"""
    if not token:
        return None
    if token.isdigit():
        return int(token)
    if token == "十":
        return 10
    if len(token) == 1:
        return _CN_DIGITS.get(token)
    if token.endswith("十"):  # 二十/三十/…/九十
        tens = _CN_DIGITS.get(token[0])
        if tens is not None:
            return tens * 10
    if "十" in token:  # 十一/十五/二十三
        head, _, tail = token.partition("十")
        tens = _CN_DIGITS.get(head) if head else 1
        ones = _CN_DIGITS.get(tail) if tail else 0
        if tens is not None and ones is not None:
            return tens * 10 + ones
    return None


_RANK_N_RE = re.compile(
    r"top\s*(\d+)"                                                 # top10
    r"|前\s*(\d+|[一二三四五六七八九十]+)\s*(?:名|位|个|大|的)"      # 前10名 / 前十的
    r"|第\s*(\d+|[一二三四五六七八九十]+)\s*名",                     # 第10名 / 第五名
    re.IGNORECASE,
)


def _parse_rank_n(question: str) -> int | None:
    """提取问题明确要求的 top-N 名次/数量。

    例如「top10」「前10名」「第5名」→ 10/10/5；「销量最高的商品」→ None（单一名次）。
    指标目录里的 top-N 指标 SQL 全是 ``LIMIT 1``，因此任何 N≠1 的诉求
    都无法用受控指标表达，必须交给 Text-to-SQL。
    """
    match = _RANK_N_RE.search(question or "")
    if not match:
        return None
    token = next((g for g in match.groups() if g is not None), None)
    return _cn_numeral_to_int(token)


# 内置 ecommerce 各分类维度的真实取值（中英对照）。受控指标的 SQL 都是固定
# 口径，无法注入 ``WHERE city='广州'`` 之类的取值过滤，所以问题里出现这些
# 「具体取值」时必须下放 Text-to-SQL。这里用已知取值词典而非正则猜测，因为
# 「订单状态」「商品品类」里的「订单/商品」是实体名而非取值，正则会把它们
# 误判成具体取值（曾导致 30 道 SQL 题里 10 道被误下放）。
_SPECIFIC_CN_VALUES = {
    # 城市
    "广州", "深圳", "佛山", "珠海", "上海", "中山", "杭州",
    # 品类
    "美妆", "数码", "家居", "户外", "宠物", "运动",
    # 渠道
    "广告", "自然流量", "推荐", "社交",
}

_SPECIFIC_EN_VALUES = {
    # 城市
    "guangzhou", "shenzhen", "foshan", "zhuhai", "shanghai", "zhongshan", "hangzhou",
    # 品类
    "beauty", "electronics", "home", "outdoor", "pet", "sports",
    # 渠道
    "ads", "organic", "referral", "social",
}


def _has_specific_dimension_value(question: str) -> bool:
    """检测问题是否带「具体维度取值」（如「广州」「家居」这类实体值），
    而非「哪个/各」这类开放问法。

    受控指标的 SQL 都是固定口径，无法注入 ``WHERE city='广州'`` 之类的
    取值过滤，所以带具体取值的问题必须下放 Text-to-SQL。
    """
    text = question or ""
    if any(value in text for value in _SPECIFIC_CN_VALUES):
        return True
    low = text.lower()
    return any(
        re.search(rf"(?<![a-z0-9]){re.escape(value)}(?![a-z0-9])", low)
        for value in _SPECIFIC_EN_VALUES
    )


_METRIC_INTENT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("gmv", re.compile(r"gmv|成交金额|总销售额|销售总额|销售额|销售金额", re.IGNORECASE)),
    ("order_count", re.compile(r"订单数|订单量|多少笔订单|下单数")),
    ("aov", re.compile(r"客单价|平均订单金额|\baov\b", re.IGNORECASE)),
    ("gross_profit", re.compile(r"毛利|利润")),
    ("return_rate", re.compile(r"退货率")),
    ("refund_amount", re.compile(r"退款额|退款金额|退款总额")),
    ("repeat_customer", re.compile(r"复购客户|回头客|复购人数")),
    ("repeat_rate", re.compile(r"复购率|占.{0,16}(?:比例|占比|百分比)")),
    ("customer_count", re.compile(r"总客户数|客户总数|多少位客户")),
    ("units_sold", re.compile(r"销售件数|总件数")),
)


def _has_multiple_metric_intents(question: str) -> bool:
    """检测复合问句是否同时询问 ≥2 个不同指标，避免单指标路由提前截断。"""
    text = question or ""
    matched = sum(1 for _, pat in _METRIC_INTENT_PATTERNS if pat.search(text))
    return matched >= 2


def route_metric_with_fallback(
    question: str,
    metrics: Sequence[Mapping[str, Any]],
    model_callable: Callable[[str], str],
    *,
    has_entity_filter: bool = False,
) -> tuple[str | None, str | None]:
    """Route to a metric ID：LLM 优先，UNSUPPORTED 时关键词确定性兜底。

    Returns ``(metric_id, source)``，其中 source 为 ``"llm"`` 或
    ``"keyword"``（均为命中），或 ``(None, None)``（未命中）。

    以下问题不做关键词兜底、也不接受全局/分布指标的误路由，一律下放 Text-to-SQL：
    1. 带时间/数值区间等额外筛选条件的问题；
    2. 同时带「排名」和「维度」信号的问题（除非 LLM 命中的是 top-N 指标）；
    3. 明确要 top-N（N≠1，如「top10」「前10名」「第5名」）的问题——目录只有 LIMIT 1；
    4. 带具体维度取值（如「广州」「家居」或实体值链接命中的取值）的问题——固定口径指标无法注入取值过滤；
    5. 同时询问多个指标的复合问句（如「GMV、订单数和客单价分别是多少」）。
    """
    if _has_multiple_metric_intents(question):
        return None, None

    rank_dim = _has_rank_dimension_signal(question)
    specific_value = _has_specific_dimension_value(question) or bool(has_entity_filter)
    rank_n = _parse_rank_n(question)
    rank_n_mismatch = rank_n is not None and rank_n != 1

    metric_id = route_metric(question, metrics, model_callable)
    if metric_id is not None:
        if rank_dim and not _is_rank_metric(metrics, metric_id):
            # LLM 把排名+维度问题误路由到全局标量或分布指标 → 交给 Text-to-SQL
            return None, None
        if rank_n_mismatch:
            # 明确要 top-N(N≠1)，目录只有 LIMIT 1 → 交给 Text-to-SQL
            return None, None
        if specific_value:
            # 带具体维度取值，固定口径指标无法过滤 → 交给 Text-to-SQL
            return None, None
        return metric_id, "llm"

    if _has_extra_filter(question) or rank_dim or specific_value or rank_n_mismatch:
        return None, None

    metric = select_metric(question, metrics)
    if metric is not None:
        return str(metric["id"]), "keyword"
    return None, None


def run_metric_question_with_router(
    question: str,
    metrics: Sequence[Mapping[str, Any]],
    db_path: str | Path,
    model_callable: Callable[[str], str],
    *,
    max_rows: int = 100,
    timeout_seconds: float = 2.0,
    has_entity_filter: bool = False,
) -> dict[str, Any]:
    """Route a question to a metric (LLM + 关键词兜底), then execute trusted SQL."""
    metric_id, route_source = route_metric_with_fallback(
        question,
        metrics,
        model_callable,
        has_entity_filter=has_entity_filter,
    )
    if metric_id is None:
        return {
            "status": "unsupported",
            "sql": None,
            "reason": "LLM 未选择任何受控指标",
        }

    metric = next(
        metric for metric in metrics if str(metric.get("id")) == metric_id
    )
    result = execute_metric(
        metric,
        db_path,
        max_rows=max_rows,
        timeout_seconds=timeout_seconds,
    )
    result["route_source"] = route_source
    return result


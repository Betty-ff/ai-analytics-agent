"""业务诊断工作流：概览 → 对比 → 趋势 → 归因 → 建议。

借鉴 olist-agent 的 `workflow.py` 思路，把「高频可复用的分析套路」抽象成
工程化能力。核心是通用执行器 :func:`run_diagnosis`：任何诊断链路只需声明
「概览/对比/趋势/归因」等步骤的 SQL + 格式化函数（趋势为可选步骤），
执行骨架（受控只读 SQL、降级、LLM 建议、汇总）由框架统一提供，不重复写。

设计要点：每一步的 format 函数**直接产出排版好的 markdown 片段**（含表格），
由 :func:`format_diagnosis_markdown` 拼成完整报告。这样「结构化数据 → 排版」
是确定性代码，Agent 拿到后只做转述、不重排版，从根上消除「LLM 重算占比、
重排表格」引入的随机瑕疵。

当前已接入两条链路：
    - 退货诊断（returns）：整体退货率 + 品类对比 + 月度趋势 + 退货原因分布
    - GMV 诊断（gmv）：整体 GMV/客单价 + 渠道对比 + 月度趋势 + 品类贡献

口径约定（对齐 knowledge/metrics.json）：
    - 订单维度退货率 = 退货订单数 ÷ 有效订单数（completed/paid），
      即 metrics.json 的 return_rate，用于对照基线 7.4%；
    - 件数维度退货率 = 退货件数 ÷ 销售件数，用于品类间横向对比
      （品类订单数分母会因「一单含多品类」重复计数，故品类对比用件数）；
    - GMV = SUM(quantity * unit_price - discount_amount)，仅有效订单，
      即 metrics.json 的 gmv_valid。

每个 format 函数签名为 ``format(rows, ctx) -> str``，返回 markdown 片段，
并可向 ``ctx`` 写入中间结果供后续步骤（对比/汇总）读取。
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from .ollama_model import create_ollama_model_callable
from .sql_guard import execute_readonly_query

# ═══════════════════════════════════════════════════
# 退货诊断：SQL + 格式化
# ═══════════════════════════════════════════════════

_RETURNS_OVERVIEW_SQL = """
SELECT
  (SELECT COUNT(DISTINCT order_id) FROM returns) AS return_orders,
  (SELECT COUNT(DISTINCT order_id) FROM orders
    WHERE status IN ('completed', 'paid')) AS valid_orders,
  (SELECT COALESCE(SUM(quantity), 0) FROM returns) AS return_qty,
  (SELECT COALESCE(SUM(oi.quantity), 0)
    FROM order_items oi
    JOIN orders o ON oi.order_id = o.order_id
    WHERE o.status IN ('completed', 'paid')) AS sold_qty,
  (SELECT COALESCE(SUM(refund_amount), 0) FROM returns) AS refund_total
""".strip()

_RETURNS_CATEGORY_SQL = """
SELECT
  p.category AS category,
  COALESCE(SUM(sold.sold_qty), 0) AS sold_qty,
  COALESCE(SUM(ret.return_qty), 0) AS return_qty
FROM products p
LEFT JOIN (
  SELECT oi.product_id, SUM(oi.quantity) AS sold_qty
  FROM order_items oi
  JOIN orders o ON o.order_id = oi.order_id
  WHERE o.status IN ('completed', 'paid')
  GROUP BY oi.product_id
) sold ON sold.product_id = p.product_id
LEFT JOIN (
  SELECT r.product_id, SUM(r.quantity) AS return_qty
  FROM returns r
  GROUP BY r.product_id
) ret ON ret.product_id = p.product_id
GROUP BY p.category
""".strip()

_RETURNS_REASON_SQL = """
SELECT reason, COUNT(*) AS cnt, COALESCE(SUM(refund_amount), 0) AS refund
FROM returns
GROUP BY reason
ORDER BY cnt DESC
""".strip()

_RETURNS_TREND_SQL = """
SELECT substr(return_date, 1, 7) AS month, COUNT(*) AS return_count
FROM returns
GROUP BY month
ORDER BY month
""".strip()

_REASON_LABELS = {
    "late_delivery": "物流延迟",
    "wrong_item": "发错商品",
    "size": "尺码不合适",
    "no_longer_needed": "不再需要",
    "quality": "质量问题",
}

# 品类退货率超过整体件数退货率的该倍数时，才判定为「异常品类」。
_RETURNS_ANOMALY_THRESHOLD = 1.5


def _append_chart(
    ctx: dict[str, Any],
    *,
    kind: str,
    title: str,
    labels: Sequence[Any],
    values: Sequence[Any],
    x_title: str,
    y_title: str,
    value_fmt: str = ",.0f",
    value_suffix: str = "",
) -> None:
    """把一张图表的确定性结构化数据写入 ctx，供 run_diagnosis 收集。

    图表数据由 format 函数在计算过程中就地产出（排序 / 换算已完成），
    保证图与报告文字同源、数字一致，不依赖 LLM。
    """
    charts = ctx.setdefault("charts", [])
    charts.append({
        "kind": kind,
        "title": title,
        "labels": list(labels),
        "values": list(values),
        "x_title": x_title,
        "y_title": y_title,
        "value_fmt": value_fmt,
        "value_suffix": value_suffix,
    })


def _returns_overview(rows: Sequence[Sequence[Any]], ctx: dict[str, Any]) -> str:
    return_orders, valid_orders, return_qty, sold_qty, refund_total = rows[0]
    return_orders = int(return_orders)
    valid_orders = int(valid_orders)
    return_qty = int(return_qty)
    sold_qty = int(sold_qty)
    refund_total = float(refund_total)
    order_rate = return_orders / valid_orders if valid_orders else 0.0
    qty_rate = return_qty / sold_qty if sold_qty else 0.0
    ctx["order_rate"] = order_rate
    ctx["qty_rate"] = qty_rate
    return "\n".join([
        f"- 退货订单 **{return_orders}** 笔 / 有效订单 **{valid_orders}** 笔，"
        f"订单维度退货率 **{order_rate:.1%}**（对照基线）",
        f"- 退货 **{return_qty}** 件 / 销售 **{sold_qty}** 件，"
        f"件数维度退货率 **{qty_rate:.1%}**",
        f"- 退款总额 **{refund_total:,.2f}** 元",
    ])


def _returns_compare(rows: Sequence[Sequence[Any]], ctx: dict[str, Any]) -> str:
    qty_rate = ctx.get("qty_rate", 0.0)
    parsed = []
    for cat, sold, ret in rows:
        sold = int(sold)
        ret = int(ret)
        rate = ret / sold if sold else 0.0
        parsed.append((str(cat), sold, ret, rate))
    parsed.sort(key=lambda x: x[3], reverse=True)

    _append_chart(
        ctx,
        kind="barh",
        title="各品类退货率对比",
        labels=[p[0] for p in parsed],
        values=[p[3] * 100 for p in parsed],
        x_title="退货率",
        y_title="品类",
        value_fmt=".1f",
        value_suffix="%",
    )

    lines = ["| 品类 | 退货率 | 退货/销售 |", "|---|---|---|"]
    for cat, sold, ret, rate in parsed:
        lines.append(f"| {cat} | {rate:.1%} | {ret}/{sold} |")
    detail = "\n".join(lines)

    worst = parsed[0] if parsed else None
    if worst is not None and worst[3] > qty_rate * _RETURNS_ANOMALY_THRESHOLD:
        detail += (
            f"\n\n退货率最高为 **{worst[0]}**（{worst[3]:.1%}），"
            f"明显高于整体 {qty_rate:.1%}，属异常品类。"
        )
    else:
        detail += (
            f"\n\n各品类退货率差异不足 1 个百分点，"
            f"无明显异常品类（整体件数维度 {qty_rate:.1%}）。"
        )
    return detail


def _returns_attribution(rows: Sequence[Sequence[Any]], ctx: dict[str, Any]) -> str:
    lines = ["| 退货原因 | 条数 | 退款金额 |", "|---|---|---|"]
    labels = []
    counts = []
    for r, c, ref in rows:
        label = _REASON_LABELS.get(str(r), str(r))
        labels.append(label)
        counts.append(int(c))
        lines.append(f"| {label} | {int(c)} | {float(ref):,.0f} 元 |")
    detail = "\n".join(lines)
    _append_chart(
        ctx,
        kind="bar",
        title="退货原因分布",
        labels=labels,
        values=counts,
        x_title="退货原因",
        y_title="条数",
    )

    top_reasons = [_REASON_LABELS.get(str(rows[i][0]), str(rows[i][0]))
                   for i in range(min(3, len(rows)))]
    if len(top_reasons) == 3:
        detail += (
            f"\n\n前三大原因为 **{top_reasons[0]}/{top_reasons[1]}/{top_reasons[2]}**。"
        )
    return detail


def _returns_trend(rows: Sequence[Sequence[Any]], ctx: dict[str, Any]) -> str:
    table, analysis, series = _trend_analysis(rows, "退货数")
    _append_chart(
        ctx,
        kind="line",
        title="退货数月度趋势",
        labels=series["months"],
        values=series["values"],
        x_title="月份",
        y_title="退货数",
    )
    return f"{table}\n\n{analysis}"


def _returns_fallback_advice(steps: Sequence[Mapping[str, Any]]) -> str:
    reason_detail = ""
    for step in steps:
        if step["name"] == "归因":
            reason_detail = step["detail"]
    hints = []
    if "物流延迟" in reason_detail or "late_delivery" in reason_detail:
        hints.append("物流延迟为主要退货原因，建议优化发货时效与配送跟踪。")
    if "发错商品" in reason_detail or "wrong_item" in reason_detail:
        hints.append("发错商品占比较高，建议强化拣货与出库复核流程。")
    if "尺码不合适" in reason_detail or "size" in reason_detail:
        hints.append("尺码不合适占比较高，建议完善商品详情页的尺码表与测量指引。")
    if not hints:
        hints.append("建议持续监控退货原因分布，针对占比最高的原因做专项治理。")
    return "；".join(hints)


# ═══════════════════════════════════════════════════
# GMV 诊断：SQL + 格式化
# ═══════════════════════════════════════════════════

_GMV_OVERVIEW_SQL = """
SELECT
  (SELECT COUNT(DISTINCT order_id) FROM orders
    WHERE status IN ('completed', 'paid')) AS valid_orders,
  (SELECT COALESCE(SUM(oi.quantity * oi.unit_price - oi.discount_amount), 0)
    FROM order_items oi
    JOIN orders o ON oi.order_id = o.order_id
    WHERE o.status IN ('completed', 'paid')) AS gmv,
  (SELECT COUNT(DISTINCT customer_id) FROM orders
    WHERE status IN ('completed', 'paid')) AS customers,
  (SELECT MIN(order_date) FROM orders) AS min_date,
  (SELECT MAX(order_date) FROM orders) AS max_date
""".strip()

_GMV_CHANNEL_SQL = """
SELECT
  o.channel AS channel,
  COUNT(DISTINCT o.order_id) AS orders,
  ROUND(SUM(oi.quantity * oi.unit_price - oi.discount_amount), 2) AS gmv
FROM orders o
JOIN order_items oi ON oi.order_id = o.order_id
WHERE o.status IN ('completed', 'paid')
GROUP BY o.channel
ORDER BY gmv DESC
""".strip()

_GMV_CATEGORY_SQL = """
SELECT
  p.category AS category,
  ROUND(SUM(oi.quantity * oi.unit_price - oi.discount_amount), 2) AS gmv
FROM order_items oi
JOIN orders o ON oi.order_id = o.order_id
JOIN products p ON oi.product_id = p.product_id
WHERE o.status IN ('completed', 'paid')
GROUP BY p.category
ORDER BY gmv DESC
""".strip()

_GMV_TREND_SQL = """
SELECT
  substr(o.order_date, 1, 7) AS month,
  ROUND(SUM(oi.quantity * oi.unit_price - oi.discount_amount), 2) AS gmv
FROM orders o
JOIN order_items oi ON oi.order_id = o.order_id
WHERE o.status IN ('completed', 'paid')
GROUP BY month
ORDER BY month
""".strip()

# 最低渠道 GMV 低于最高渠道该比例时，判定为「明显偏弱」。
_GMV_CHANNEL_WEAK_RATIO = 0.4


def _gmv_overview(rows: Sequence[Sequence[Any]], ctx: dict[str, Any]) -> str:
    valid_orders, gmv, customers, min_date, max_date = rows[0]
    valid_orders = int(valid_orders)
    gmv = float(gmv)
    customers = int(customers)
    aov = gmv / valid_orders if valid_orders else 0.0
    ctx["gmv"] = gmv
    ctx["valid_orders"] = valid_orders
    return "\n".join([
        f"- 有效订单 **{valid_orders:,}** 笔，GMV **{gmv:,.2f}** 元，"
        f"客单价 **{aov:,.2f}** 元（对照基线）",
        f"- 下单客户 **{customers:,}** 位，时间跨度 **{min_date} ~ {max_date}**",
    ])


def _gmv_compare(rows: Sequence[Sequence[Any]], ctx: dict[str, Any]) -> str:
    parsed = [(str(ch), int(orders), float(gmv))
              for ch, orders, gmv in rows]
    parsed.sort(key=lambda x: x[2], reverse=True)

    _append_chart(
        ctx,
        kind="bar",
        title="各渠道 GMV 对比",
        labels=[p[0] for p in parsed],
        values=[p[2] for p in parsed],
        x_title="渠道",
        y_title="GMV (元)",
    )

    lines = ["| 渠道 | GMV | 订单数 |", "|---|---|---|"]
    for ch, orders, gmv in parsed:
        lines.append(f"| {ch} | {gmv:,.0f} | {orders} |")
    detail = "\n".join(lines)

    if parsed:
        strongest = parsed[0]
        weakest = parsed[-1]
        if weakest[2] < strongest[2] * _GMV_CHANNEL_WEAK_RATIO:
            detail += (
                f"\n\n**{weakest[0]}** 渠道 GMV 仅为 **{strongest[0]}** 的 "
                f"{weakest[2] / strongest[2]:.0%}，明显偏弱，值得关注。"
            )
        else:
            detail += "\n\n各渠道 GMV 分布相对均衡。"
    return detail


def _gmv_attribution(rows: Sequence[Sequence[Any]], ctx: dict[str, Any]) -> str:
    total_gmv = ctx.get("gmv", 0.0)
    parsed = [(str(cat), float(gmv)) for cat, gmv in rows]
    parsed.sort(key=lambda x: x[1], reverse=True)

    _append_chart(
        ctx,
        kind="bar",
        title="各品类 GMV 贡献",
        labels=[p[0] for p in parsed],
        values=[p[1] for p in parsed],
        x_title="品类",
        y_title="GMV (元)",
    )

    lines = ["| 品类 | GMV | 占比 |", "|---|---|---|"]
    for cat, gmv in parsed:
        pct = gmv / total_gmv * 100 if total_gmv else 0.0
        lines.append(f"| {cat} | {gmv:,.0f} | {pct:.1f}% |")
    detail = "\n".join(lines)

    if parsed and total_gmv > 0:
        top = parsed[0]
        bottom = parsed[-1]
        detail += (
            f"\n\n贡献最高 **{top[0]}**（占比 {top[1] / total_gmv:.1%}），"
            f"最低 **{bottom[0]}**（{bottom[1] / total_gmv:.1%}），"
            f"品类间差异幅度 {top[1] / bottom[1]:.1f} 倍。"
        )
    return detail


def _gmv_trend(rows: Sequence[Sequence[Any]], ctx: dict[str, Any]) -> str:
    table, analysis, series = _trend_analysis(rows, "GMV")
    _append_chart(
        ctx,
        kind="line",
        title="GMV 月度趋势",
        labels=series["months"],
        values=series["values"],
        x_title="月份",
        y_title="GMV (元)",
    )
    return f"{table}\n\n{analysis}"


def _gmv_fallback_advice(steps: Sequence[Mapping[str, Any]]) -> str:
    return "建议聚焦 GMV 贡献偏低或明显偏弱的渠道/品类，做针对性的运营与投放优化。"


def _trend_analysis(rows: Sequence[Sequence[Any]], value_name: str) -> tuple[str, str, dict[str, Any]]:
    """对月度序列做确定性趋势分析，返回 (表格 markdown, 分析文本, 序列数据)。

    序列数据含 ``months`` / ``values``，供图表生成器复用，避免重复解析。
    趋势方向、峰值/谷值、末月截断判断均由代码算出，不依赖 LLM，
    遵循「确定性工作归代码」原则。
    """
    months = [str(m) for m, _ in rows]
    values = [float(v) for _, v in rows]

    lines = [f"| 月份 | {value_name} |", "|---|---|"]
    for month, value in zip(months, values):
        lines.append(f"| {month} | {value:,.0f} |")
    table = "\n".join(lines)

    peak_idx = max(range(len(values)), key=values.__getitem__)
    valley_idx = min(range(len(values)), key=values.__getitem__)

    # 趋势方向：排除末月（可能截断）后，后半段 vs 前半段均值
    n = len(values)
    direction = "样本不足，难以判断"
    if n >= 6:
        half = n // 2
        first = sum(values[:half]) / half
        second = sum(values[half:-1]) / max(n - half - 1, 1)
        if second > first * 1.1:
            direction = "上升"
        elif second < first * 0.9:
            direction = "下降"
        else:
            direction = "平稳"

    analysis = (
        f"整体趋势 **{direction}**；"
        f"峰值 {months[peak_idx]}（{values[peak_idx]:,.0f}）、"
        f"谷值 {months[valley_idx]}（{values[valley_idx]:,.0f}）。"
    )

    if n >= 2:
        avg_without_last = sum(values[:-1]) / (n - 1)
        if avg_without_last > 0 and values[-1] < avg_without_last * 2 / 3:
            analysis += (
                f" 末月 {months[-1]} 的 {value_name} 仅为其他月均值的 "
                f"{values[-1] / avg_without_last:.0%}，疑为数据截断"
                f"（末月数据不完整），不宜作为业务下滑信号。"
            )
    return table, analysis, {"months": months, "values": values}


# ═══════════════════════════════════════════════════
# 通用诊断执行器
# ═══════════════════════════════════════════════════

_ADVICE_SYSTEM_PROMPT = (
    "你是一名电商数据分析专家。基于诊断前三步的真实证据，给出简短、"
    "可执行的业务建议。要求：1) 若有异常/偏弱的环节则优先治理，若分布"
    "均衡则聚焦主要驱动因素；2) 建议具体、可落地，不要空泛套话；"
    "3) 不编造证据之外的数据；4) 用中文，控制在 150 字以内，分 2-3 条。"
)

_CN_NUMERALS = ["一", "二", "三", "四", "五", "六", "七"]


def format_diagnosis_markdown(result: Mapping[str, Any], label: str) -> str:
    """把诊断结构化结果渲染成排版好的 markdown 报告。

    各步 detail 已是 markdown 片段，此处只负责按顺序加「一、二、三…」
    序号标题与分段拼装，使「排版」这一步完全确定、不依赖 LLM。
    """
    if result.get("status") != "ok":
        return f"# {label}\n\n{result.get('summary', '诊断失败')}"

    lines = [f"# {label}"]
    for index, step in enumerate(result.get("steps", [])):
        num = _CN_NUMERALS[index] if index < len(_CN_NUMERALS) else str(index + 1)
        lines.append(f"## {num}、{step['name']}")
        lines.append(str(step["detail"]))
    return "\n\n".join(lines)


def run_diagnosis(
    pipeline: Mapping[str, Any],
    db_path: str | Path,
    advice_callable: Callable[[str], str] | None = None,
    *,
    max_rows: int = 100,
    timeout_seconds: float = 10.0,
) -> dict[str, Any]:
    """通用诊断执行器。

    ``pipeline`` 需提供：
        - ``label``：诊断名称（用于汇总文案）；
        - ``overview`` / ``compare`` / ``attribution``：三步声明，
          每步为 ``{"name", "sql", "format"}``，其中 format 签名为
          ``format(rows, ctx) -> str``（返回 markdown 片段）；
        - ``fallback_advice``（可选）：LLM 建议失败时的规则兜底；
        - ``summary``（可选）：``summary(steps, ctx) -> str``。

    概览失败 → 整体失败；对比/归因失败 → 该步标记失败、不阻断。
    """
    steps: list[dict[str, Any]] = []
    ctx: dict[str, Any] = {}

    overview = pipeline["overview"]
    result = _run_step(overview["name"], overview["sql"], db_path,
                       max_rows=max_rows, timeout_seconds=timeout_seconds)
    if result["status"] != "ok":
        steps.append({"name": overview["name"], "detail": f"失败: {result['error']}"})
        return {
            "status": "error",
            "steps": steps,
            "summary": f"{pipeline['label']}失败：概览数据不可用。",
            "charts": ctx.get("charts", []),
        }
    steps.append({
        "name": overview["name"],
        "detail": overview["format"](result["rows"], ctx),
    })

    for key in ("compare", "trend", "attribution"):
        step_def = pipeline.get(key)
        if step_def is None:
            continue
        result = _run_step(step_def["name"], step_def["sql"], db_path,
                           max_rows=max_rows, timeout_seconds=timeout_seconds)
        if result["status"] == "ok":
            detail = step_def["format"](result["rows"], ctx)
            steps.append({"name": step_def["name"], "detail": detail})
        else:
            steps.append({
                "name": step_def["name"],
                "detail": f"失败: {result['error']}",
            })

    advice = _generate_advice(steps, advice_callable, pipeline)
    steps.append({"name": "建议", "detail": advice})

    summarize = pipeline.get("summary")
    summary = summarize(steps, ctx) if summarize else \
        f"{pipeline['label']}完成，详见各步结论。"
    return {
        "status": "ok",
        "steps": steps,
        "summary": summary,
        "charts": ctx.get("charts", []),
    }


def _run_step(
    name: str,
    sql: str,
    db_path: str | Path,
    *,
    max_rows: int,
    timeout_seconds: float,
) -> dict[str, Any]:
    """执行单步受控 SQL，返回 {status, rows} 或 {status, error}。"""
    try:
        result = execute_readonly_query(
            db_path,
            sql,
            max_rows=max_rows,
            timeout_seconds=timeout_seconds,
        )
        return {"status": "ok", "rows": result["rows"]}
    except Exception as exc:  # noqa: BLE001 — 诊断需降级而非崩溃
        return {"status": "error", "error": str(exc)}


def _generate_advice(
    steps: Sequence[Mapping[str, Any]],
    advice_callable: Callable[[str], str] | None,
    pipeline: Mapping[str, Any],
) -> str:
    """LLM 生成建议；调用失败或未注入时降级到 pipeline 的规则建议。"""
    evidence = "\n".join(
        f"- {step['name']}: {step['detail']}" for step in steps
    )
    callable_ = advice_callable
    if callable_ is None:
        try:
            callable_ = create_ollama_model_callable(temperature=0.3)
        except Exception:
            callable_ = None

    if callable_ is not None:
        try:
            prompt = (
                f"{_ADVICE_SYSTEM_PROMPT}\n\n"
                f"诊断证据：\n{evidence}\n\n请给出建议："
            )
            advice = callable_(prompt).strip()
            if advice:
                return advice
        except Exception:
            pass

    fallback = pipeline.get("fallback_advice")
    if fallback is not None:
        return fallback(steps)
    return "建议持续监控关键指标，针对异常或偏弱环节做专项治理。"


# ═══════════════════════════════════════════════════
# 链路声明与便捷入口
# ═══════════════════════════════════════════════════

RETURNS_PIPELINE: dict[str, Any] = {
    "label": "退货诊断",
    "overview": {"name": "概览", "sql": _RETURNS_OVERVIEW_SQL,
                 "format": _returns_overview},
    "compare": {"name": "对比", "sql": _RETURNS_CATEGORY_SQL,
                "format": _returns_compare},
    "trend": {"name": "趋势", "sql": _RETURNS_TREND_SQL,
              "format": _returns_trend},
    "attribution": {"name": "归因", "sql": _RETURNS_REASON_SQL,
                    "format": _returns_attribution},
    "fallback_advice": _returns_fallback_advice,
    "summary": lambda steps, ctx: (
        f"退货诊断完成：订单维度退货率 {ctx.get('order_rate', 0):.1%}，"
        f"详见各步结论。"
    ),
}

GMV_PIPELINE: dict[str, Any] = {
    "label": "GMV 诊断",
    "overview": {"name": "概览", "sql": _GMV_OVERVIEW_SQL,
                 "format": _gmv_overview},
    "compare": {"name": "对比", "sql": _GMV_CHANNEL_SQL,
                "format": _gmv_compare},
    "trend": {"name": "趋势", "sql": _GMV_TREND_SQL,
              "format": _gmv_trend},
    "attribution": {"name": "归因", "sql": _GMV_CATEGORY_SQL,
                    "format": _gmv_attribution},
    "fallback_advice": _gmv_fallback_advice,
    "summary": lambda steps, ctx: (
        f"GMV 诊断完成：GMV {ctx.get('gmv', 0):,.0f} 元，"
        f"详见各步结论。"
    ),
}


def run_returns_diagnosis(
    db_path: str | Path,
    advice_callable: Callable[[str], str] | None = None,
    *,
    max_rows: int = 100,
    timeout_seconds: float = 10.0,
) -> dict[str, Any]:
    """退货诊断诊断工作流（便捷入口）。"""
    return run_diagnosis(
        RETURNS_PIPELINE,
        db_path,
        advice_callable,
        max_rows=max_rows,
        timeout_seconds=timeout_seconds,
    )


def run_gmv_diagnosis(
    db_path: str | Path,
    advice_callable: Callable[[str], str] | None = None,
    *,
    max_rows: int = 100,
    timeout_seconds: float = 10.0,
) -> dict[str, Any]:
    """GMV 诊断诊断工作流（便捷入口）。"""
    return run_diagnosis(
        GMV_PIPELINE,
        db_path,
        advice_callable,
        max_rows=max_rows,
        timeout_seconds=timeout_seconds,
    )

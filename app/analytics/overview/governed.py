"""看板口径层：让「经营总览」和「智能问数」共用同一份指标注册表。

看板原先的 KPI 与三张金额类图表都从订单级清洗 CSV 聚合，而这份 CSV 是
按订单表全部状态导出的（没有 status 列）。于是看板一直显示「全量口径」：
总销售额 ≈ 1,143.1 万、退货率 ≈ 6.5%；智能问数走的却是 metrics.json 里
的「有效订单（completed / paid）」口径：总销售额 ≈ 994.3 万、退货率
7.40%。同一块屏幕两套数字，用户无法判断哪个可信。

这里不再让看板自己算一遍：每个 KPI / 图表都按指标 id 去查
`config.get_active_metrics_path()`（内置 5 表 = metrics.json，动态数据源 =
wide_metrics.json），用 `sql_rag.metrics.execute_metric` 执行与智能问数
完全相同的 SQL，因此两边永远同源同口径。某个指标缺失或查询失败时直接
跳过该槽位，由调用方回退到原来的 CSV 结果，看板不会因为一个指标挂掉。

导出：
    governed_kpis   —— {slot: {"value", "kind", "note", "metric_id"}}
    governed_charts —— {"sales_trend": Figure, ...}，键与 gradio 侧 charts 对齐
    basis_label     —— 口径标签（写进看板状态条）
    footnote        —— 口径脚注（写进看板底部）
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import plotly.graph_objects as go

from app import config
from app.sql_rag.metrics import execute_metric

# KPI 槽位 → (内置指标 id, 宽表指标 id)。宽表没有商品成本，故利润无宽表版本。
_KPI_METRICS: dict[str, tuple[str, str | None]] = {
    "orders": ("total_order_count", "wide_orders"),
    "sales": ("gmv_valid", "wide_gmv"),
    "customers": ("customer_count", "wide_customer_count"),
    "return_rate": ("return_rate", "wide_return_rate"),
    "profit": ("gross_profit", None),
}

_KPI_KINDS = {
    "orders": "int",
    "sales": "money",
    "customers": "int",
    "return_rate": "pct",
    "profit": "money",
}

# 指标卡片下方的口径说明，跟着指标 id 走，避免文案和执行口径脱节。
_KPI_NOTES = {
    "total_order_count": "全部订单（含取消/退款）",
    "wide_orders": "全部订单记录",
    "gmv_valid": "有效订单 GMV，已扣折扣",
    "wide_gmv": "宽表销售额合计",
    "customer_count": "注册客户总数（含未下单）",
    "wide_customer_count": "宽表去重客户数",
    "return_rate": "退货订单 ÷ 有效订单",
    "wide_return_rate": "退货记录占比",
    "gross_profit": "有效订单毛利（已扣成本）",
}

# 图表键与 app.py 里的 charts dict 保持一致，可直接 update 覆盖。
_CHART_METRICS: dict[str, tuple[str, str | None]] = {
    "sales_trend": ("monthly_gmv", "wide_monthly_gmv"),
    "category_pie": ("category_sales", "wide_category_sales"),
    "region_bar": ("city_gmv", "wide_region_sales"),
    "return_rate": ("category_return_rate", None),
    "profit": ("category_gross_profit", None),
}

_CHART_KINDS = {
    "sales_trend": "bar",
    "category_pie": "pie",
    "region_bar": "barh",
    "return_rate": "barh",
    "profit": "barh",
}

_FOOTNOTES = {
    "builtin": (
        "口径已与「智能问数」对齐：销售额 = 有效订单成交额（已扣明细折扣）；"
        "退货率 = 退货订单数 ÷ 有效订单数；客户数 = 注册客户总数；"
        "总毛利 = 有效订单成交额 − 商品成本。"
    ),
    "wide": (
        "口径已与「智能问数」对齐：当前为宽表数据源，销售额 = 宽表 total_amount 合计；"
        "退货率 = 退货记录占比；客户数 = 宽表去重客户数；宽表无成本字段，不计算毛利。"
    ),
}


# ═══════════════════════════════════════════════════════════
# 指标注册表上下文
# ═══════════════════════════════════════════════════════════

def load_metrics(path: str | Path | None = None) -> list[dict[str, Any]]:
    """读取当前激活的指标注册表（与智能问数同一份文件）。"""
    metrics_path = Path(path or config.get_active_metrics_path())
    data = json.loads(metrics_path.read_text(encoding="utf-8"))
    return [m for m in data if isinstance(m, Mapping) and m.get("id")]


def _context(
    metrics: Sequence[Mapping[str, Any]] | None = None,
    db_path: str | Path | None = None,
) -> tuple[dict[str, Mapping[str, Any]], bool, str]:
    """返回 (指标索引, 是否宽表模式, 数据库路径)。"""
    items = list(metrics) if metrics is not None else load_metrics()
    index = {str(m["id"]): m for m in items}
    wide = any(str(m.get("id", "")).startswith("wide_") for m in items)
    return index, wide, str(db_path or config.get_active_db_path())


def _metric_for(
    index: Mapping[str, Mapping[str, Any]],
    wide: bool,
    builtin_id: str,
    wide_id: str | None,
) -> Mapping[str, Any] | None:
    """只在当前数据源自己的指标里找，不跨数据源借用（表结构不同）。"""
    metric_id = wide_id if wide else builtin_id
    return index.get(metric_id) if metric_id else None


def _scalar(metric: Mapping[str, Any], db_path: str) -> float | None:
    result = execute_metric(metric, db_path, max_rows=1)
    rows = result.get("rows") or []
    if not rows or not rows[0]:
        return None
    try:
        return float(rows[0][0])
    except (TypeError, ValueError):
        return None


def _pairs(metric: Mapping[str, Any], db_path: str) -> list[tuple[str, float]]:
    """取「第 0 列 = 维度标签、第 1 列 = 数值」，与各指标 SQL 的列顺序一致。"""
    result = execute_metric(metric, db_path, max_rows=60)
    pairs: list[tuple[str, float]] = []
    for row in result.get("rows") or []:
        if len(row) < 2:
            continue
        try:
            pairs.append((str(row[0]), float(row[1])))
        except (TypeError, ValueError):
            continue
    return pairs


# ═══════════════════════════════════════════════════════════
# 口径化 KPI 与图表
# ═══════════════════════════════════════════════════════════

def governed_kpis(
    metrics: Sequence[Mapping[str, Any]] | None = None,
    db_path: str | Path | None = None,
) -> dict[str, dict[str, Any]]:
    """按指标注册表取看板 KPI。缺指标/查询失败的槽位不出现在返回值里。"""
    index, wide, db = _context(metrics, db_path)
    out: dict[str, dict[str, Any]] = {}
    for slot, (builtin_id, wide_id) in _KPI_METRICS.items():
        metric = _metric_for(index, wide, builtin_id, wide_id)
        if metric is None:
            continue
        try:
            value = _scalar(metric, db)
        except Exception:
            continue
        if value is None:
            continue
        metric_id = str(metric["id"])
        out[slot] = {
            "value": value,
            "kind": _KPI_KINDS[slot],
            "note": _KPI_NOTES.get(metric_id, ""),
            "metric_id": metric_id,
        }
    return out


def _figure(kind: str, pairs: Iterable[tuple[str, float]]) -> go.Figure:
    labels = [p[0] for p in pairs]
    values = [p[1] for p in pairs]
    if kind == "pie":
        return go.Figure(go.Pie(labels=labels, values=values, hole=0.45))
    if kind == "barh":
        return go.Figure(go.Bar(x=values, y=labels, orientation="h"))
    return go.Figure(go.Bar(x=labels, y=values))


def governed_charts(
    metrics: Sequence[Mapping[str, Any]] | None = None,
    db_path: str | Path | None = None,
) -> dict[str, go.Figure]:
    """按指标注册表生成图表（Plotly Figure），键与 gradio 的 charts dict 对齐。"""
    index, wide, db = _context(metrics, db_path)
    out: dict[str, go.Figure] = {}
    for key, (builtin_id, wide_id) in _CHART_METRICS.items():
        metric = _metric_for(index, wide, builtin_id, wide_id)
        if metric is None:
            continue
        try:
            pairs = _pairs(metric, db)
        except Exception:
            continue
        if len(pairs) < 2:  # 单值没有画图意义，交给调用方回退
            continue
        out[key] = _figure(_CHART_KINDS[key], pairs)
    return out


# ═══════════════════════════════════════════════════════════
# 口径标签 / 脚注
# ═══════════════════════════════════════════════════════════

def basis_label(metrics: Sequence[Mapping[str, Any]] | None = None, *, wide: bool | None = None) -> str:
    if wide is None:
        _, wide, _ = _context(metrics)
    return "宽表全量口径" if wide else "有效订单口径 completed/paid"


def footnote(metrics: Sequence[Mapping[str, Any]] | None = None, *, wide: bool | None = None) -> str:
    if wide is None:
        _, wide, _ = _context(metrics)
    return _FOOTNOTES["wide" if wide else "builtin"]


def build_overview_payload_for_dataset(
    db_path: str | Path,
    metrics_path: str | Path,
    artifacts_dir: str | Path,
) -> dict:
    """为指定租户/数据集生成独立的经营总览口径载荷，不依赖全局 config 状态。"""
    import json
    from app.analytics.visualization_module import generate_all_charts

    resolved_metrics = Path(metrics_path)
    metrics = json.loads(resolved_metrics.read_text(encoding="utf-8"))
    kpis = governed_kpis(metrics=metrics, db_path=db_path)
    charts_gov = governed_charts(metrics=metrics, db_path=db_path)
    plotly_charts = generate_all_charts(data_dir=str(artifacts_dir), db_path=str(db_path))
    is_wide = resolved_metrics.name == "wide_metrics.json"
    return {
        "kpis": kpis,
        "governed_charts": charts_gov,
        "plotly_charts": plotly_charts,
        "basis_label": basis_label(wide=is_wide),
        "footnote": footnote(wide=is_wide),
        "is_wide": is_wide,
    }

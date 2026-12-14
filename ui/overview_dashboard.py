"""经营总览 ECharts 看板。

把现有 Plotly 图表（visualization_module.generate_all_charts）里的数据转成
ECharts option，由 app.py 的 gr.HTML 组件渲染。所有聚合都在 Python
侧完成，前端只做 JSON.parse + setOption，避免两套聚合逻辑各算各的。

导出：
    ECHARTS_CDNS —— 首屏渲染后按需异步加载的 ECharts 镜像列表（不再阻塞页面）
    MARKUP        —— gr.HTML(html_template=...)
    CSS           —— gr.HTML(css_template=...)
    JS            —— gr.HTML(js_on_load=...)
    build_payload —— 生成给前端的 JSON 字符串
"""
from __future__ import annotations

import json
import math

import pandas as pd

ECHARTS_CDNS = (
    "https://cdn.staticfile.org/echarts/5.5.0/echarts.min.js",
    "https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js",
    "https://cdn.bootcdn.net/ajax/libs/echarts/5.5.0/echarts.min.js",
)

_FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif"
SUBTITLE = "全店销售、客户与商品结构一屏掌握"
_INK = "#0f172a"
_INK_2 = "#475569"
_MUTED = "#64748b"
_AXIS = "#e5e7eb"
_GRID = "#f1f5f9"

# 克制、高区分度的商务数据色板
PALETTE = [
    "#1d4ed8", "#0284c7", "#0f766e", "#d97706", "#4f46e5",
    "#64748b", "#059669", "#7c3aed", "#0891b2", "#475569",
]


# ═══════════════════════════════════════════════════════════
# 基础工具
# ═══════════════════════════════════════════════════════════

def _num(v) -> float:
    """把 numpy / None / NaN 统一成「可 JSON 序列化的 float」。"""
    try:
        f = float(v)
    except Exception:
        return 0.0
    if math.isnan(f) or math.isinf(f):
        return 0.0
    return f


def _fmt_money(v: float) -> str:
    v = _num(v)
    if abs(v) >= 1e8:
        return f"¥{v / 1e8:,.2f} 亿"
    if abs(v) >= 1e4:
        return f"¥{v / 1e4:,.1f} 万"
    return f"¥{v:,.0f}"


def _traces(fig):
    try:
        return list(fig.data) if fig is not None else []
    except Exception:
        return []


def _arr(trace, name):
    v = getattr(trace, name, None)
    if v is None:
        return None
    try:
        return list(v)
    except Exception:
        return None


def _tooltip(trigger="axis", extra=None):
    base = {
        "trigger": trigger,
        "confine": True,
        "backgroundColor": "#ffffff",
        "borderColor": "#e5e7eb",
        "borderWidth": 1,
        "padding": [8, 12],
        "textStyle": {"color": _INK, "fontSize": 12, "fontFamily": _FONT},
        "extraCssText": "box-shadow: 0 8px 20px -10px rgba(15,23,42,0.18); border-radius: 8px;",
    }
    if extra:
        base.update(extra)
    return base


def _empty_option(text: str) -> dict:
    return {
        "tooltip": {"show": False},
        "xAxis": {"show": False},
        "yAxis": {"show": False},
        "series": [],
        "graphic": [{
            "type": "text", "left": "center", "top": "middle",
            "style": {"text": text, "fill": "#94a3b8", "fontSize": 13, "fontFamily": _FONT},
        }],
    }


# ═══════════════════════════════════════════════════════════
# 七类图表 → ECharts option
# ═══════════════════════════════════════════════════════════

def _trend_option(fig):
    trs = _traces(fig)
    if not trs or getattr(trs[0], "type", None) != "bar":
        return _empty_option("暂无销售趋势数据")
    xs = _arr(trs[0], "x") or []
    ys = _arr(trs[0], "y") or []
    months, sales = [], []
    for x, y in zip(xs, ys):
        try:
            months.append(pd.Timestamp(x).strftime("%Y-%m"))
        except Exception:
            months.append(str(x))
        sales.append(round(_num(y), 2))
    ma = []
    for i in range(len(sales)):
        w = sales[max(0, i - 2): i + 1]
        ma.append(round(sum(w) / len(w), 2))
    return {
        "textStyle": {"fontFamily": _FONT},
        "tooltip": _tooltip("axis", {"axisPointer": {"type": "shadow"}}),
        "legend": {
            "top": 0, "right": 0, "itemWidth": 10, "itemHeight": 10, "icon": "roundRect",
            "textStyle": {"color": _MUTED, "fontSize": 11.5},
        },
        "grid": {"left": 8, "right": 12, "top": 34, "bottom": 8, "containLabel": True},
        "xAxis": {
            "type": "category", "data": months,
            "axisLine": {"lineStyle": {"color": _AXIS}},
            "axisTick": {"show": False},
            "axisLabel": {"color": _MUTED, "fontSize": 11, "margin": 10},
        },
        "yAxis": {
            "type": "value",
            "splitLine": {"lineStyle": {"color": _GRID}},
            "axisLabel": {"color": _MUTED, "fontSize": 11},
        },
        "series": [
            {
                "name": "月销售额", "type": "bar", "data": sales, "barMaxWidth": 24,
                "itemStyle": {"color": "#1d4ed8", "borderRadius": [4, 4, 0, 0]},
                "emphasis": {"itemStyle": {"color": "#1e40af"}},
            },
            {
                "name": "3 月移动平均", "type": "line", "data": ma, "smooth": True,
                "symbol": "circle", "symbolSize": 5, "showSymbol": False,
                "lineStyle": {"color": "#d97706", "width": 2},
                "itemStyle": {"color": "#d97706"},
            },
        ],
    }


def _pie_option(fig):
    trs = _traces(fig)
    if not trs:
        return _empty_option("暂无品类数据")
    labels = _arr(trs[0], "labels") or []
    values = _arr(trs[0], "values") or []
    data = [
        {"name": str(n), "value": round(_num(v), 2)}
        for n, v in zip(labels, values)
    ]
    if not data:
        return _empty_option("暂无品类数据")
    return {
        "color": PALETTE,
        "textStyle": {"fontFamily": _FONT},
        "tooltip": _tooltip("item", {"formatter": "{b}<br/>¥{c} ({d}%)"}),
        "legend": {
            "type": "scroll", "orient": "vertical", "right": 4, "top": "middle",
            "textStyle": {"color": _INK_2, "fontSize": 11.5},
            "itemWidth": 9, "itemHeight": 9, "itemGap": 10, "icon": "circle",
        },
        "series": [{
            "type": "pie", "radius": ["46%", "70%"], "center": ["36%", "50%"],
            "avoidLabelOverlap": True, "label": {"show": False},
            "itemStyle": {"borderColor": "#ffffff", "borderWidth": 2, "borderRadius": 4},
            "emphasis": {
                "scaleSize": 4,
                "label": {"show": True, "fontWeight": 600, "fontSize": 12, "color": _INK},
            },
            "data": data,
        }],
    }


def _region_option(fig):
    trs = _traces(fig)
    if not trs:
        return _empty_option("暂无地区数据")
    names = _arr(trs[0], "y") or []
    values = _arr(trs[0], "x") or []
    pairs = [(str(n), round(_num(v), 2)) for n, v in zip(names, values)]
    if not pairs:
        return _empty_option("暂无地区数据")
    pairs.sort(key=lambda p: p[1])
    return {
        "textStyle": {"fontFamily": _FONT},
        "tooltip": _tooltip("axis", {"axisPointer": {"type": "shadow"}}),
        "grid": {"left": 8, "right": 24, "top": 10, "bottom": 8, "containLabel": True},
        "xAxis": {
            "type": "value",
            "splitLine": {"lineStyle": {"color": _GRID}},
            "axisLabel": {"color": _MUTED, "fontSize": 11},
        },
        "yAxis": {
            "type": "category", "data": [p[0] for p in pairs],
            "axisLine": {"lineStyle": {"color": _AXIS}}, "axisTick": {"show": False},
            "axisLabel": {"color": _INK_2, "fontSize": 11.5},
        },
        "series": [{
            "name": "销售额",
            "type": "bar", "data": [p[1] for p in pairs], "barMaxWidth": 14,
            "itemStyle": {"color": "#1d4ed8", "borderRadius": [0, 4, 4, 0]},
            "emphasis": {"itemStyle": {"color": "#1e40af"}},
        }],
    }


def _rfm_option(fig):
    trs = _traces(fig)
    if not trs:
        return _empty_option("暂无客户分群数据")
    per = max(80, 1200 // max(1, len(trs)))
    series = []
    for i, tr in enumerate(trs):
        xs = _arr(tr, "x") or []
        zs = _arr(tr, "z") or []
        pts = [[int(_num(x)), round(_num(z), 2)] for x, z in zip(xs, zs)]
        if len(pts) > per:
            step = max(1, len(pts) // per)
            pts = pts[::step][:per]
        name = getattr(tr, "name", None) or f"分群 {i + 1}"
        series.append({
            "name": name, "type": "scatter", "data": pts, "symbolSize": 5.5,
            "itemStyle": {"color": PALETTE[i % len(PALETTE)], "opacity": 0.68},
            "emphasis": {"scale": 1.6, "itemStyle": {"opacity": 1}},
        })
    return {
        "textStyle": {"fontFamily": _FONT},
        "tooltip": _tooltip("item", {"formatter": "{a}<br/>最近购买：{c}"}),
        "legend": {
            "type": "scroll", "top": 0, "right": 0,
            "textStyle": {"color": _MUTED, "fontSize": 11.5},
            "itemWidth": 9, "itemHeight": 9, "icon": "circle",
        },
        "grid": {"left": 12, "right": 16, "top": 34, "bottom": 34, "containLabel": True},
        "xAxis": {
            "type": "value",
            "name": "Recency（天）",
            "nameLocation": "middle",
            "nameGap": 22,
            "nameTextStyle": {"color": _MUTED, "fontSize": 11},
            "axisLine": {"lineStyle": {"color": _AXIS}},
            "splitLine": {"lineStyle": {"color": _GRID}},
            "axisLabel": {"color": _MUTED, "fontSize": 11},
        },
        "yAxis": {
            "type": "value",
            "name": "Monetary（¥）",
            "nameTextStyle": {"color": _MUTED, "fontSize": 11, "align": "left"},
            "splitLine": {"lineStyle": {"color": _GRID}},
            "axisLabel": {"color": _MUTED, "fontSize": 11},
        },
        "series": series,
    }


def _return_option(fig):
    trs = _traces(fig)
    if not trs:
        return _empty_option("暂无退货数据")
    names = _arr(trs[0], "y") or []
    values = _arr(trs[0], "x") or []
    pairs = [(str(n), _num(v)) for n, v in zip(names, values)]
    if not pairs:
        return _empty_option("暂无退货数据")
    if max(v for _, v in pairs) <= 1.5:  # 原始值是 0~1 的比例
        pairs = [(n, v * 100.0) for n, v in pairs]
    pairs.sort(key=lambda p: p[1])
    data = [{
        "value": round(v, 2),
        "itemStyle": {
            "color": "#dc2626" if v >= 10 else "#0f766e",
            "borderRadius": [0, 4, 4, 0],
        },
    } for _, v in pairs]
    return {
        "textStyle": {"fontFamily": _FONT},
        "tooltip": _tooltip("axis", {"axisPointer": {"type": "shadow"}, "valueFormatter": None}),
        "grid": {"left": 8, "right": 32, "top": 10, "bottom": 8, "containLabel": True},
        "xAxis": {
            "type": "value",
            "splitLine": {"lineStyle": {"color": _GRID}},
            "axisLabel": {"color": _MUTED, "fontSize": 11, "formatter": "{value}%"},
        },
        "yAxis": {
            "type": "category", "data": [p[0] for p in pairs],
            "axisLine": {"lineStyle": {"color": _AXIS}}, "axisTick": {"show": False},
            "axisLabel": {"color": _INK_2, "fontSize": 11.5},
        },
        "series": [{"name": "退货率 (%)", "type": "bar", "data": data, "barMaxWidth": 14}],
    }


def _feature_option(fig):
    trs = _traces(fig)
    if not trs:
        return _empty_option("暂无模型特征数据")
    names = _arr(trs[0], "y") or []
    values = _arr(trs[0], "x") or []
    pairs = [(str(n), round(_num(v), 4)) for n, v in zip(names, values)]
    if not pairs:
        return _empty_option("暂无模型特征数据")
    pairs.sort(key=lambda p: p[1])
    return {
        "textStyle": {"fontFamily": _FONT},
        "tooltip": _tooltip("axis", {"axisPointer": {"type": "shadow"}}),
        "grid": {"left": 8, "right": 52, "top": 10, "bottom": 8, "containLabel": True},
        "xAxis": {
            "type": "value",
            "splitLine": {"lineStyle": {"color": _GRID}},
            "axisLabel": {"color": _MUTED, "fontSize": 11},
        },
        "yAxis": {
            "type": "category", "data": [p[0] for p in pairs],
            "axisLine": {"lineStyle": {"color": _AXIS}}, "axisTick": {"show": False},
            "axisLabel": {"color": _INK_2, "fontSize": 11.5},
        },
        "series": [{
            "name": "特征重要性",
            "type": "bar", "data": [p[1] for p in pairs], "barMaxWidth": 14,
            "itemStyle": {"color": "#4f46e5", "borderRadius": [0, 4, 4, 0]},
            "label": {"show": True, "position": "right", "fontSize": 11, "color": _MUTED},
        }],
    }


def _profit_option(fig):
    trs = _traces(fig)
    if not trs:
        return _empty_option("当前数据集无利润字段")
    t = trs[0]
    x = _arr(t, "x") or []
    y = _arr(t, "y") or []
    horizontal = getattr(t, "orientation", None) == "h" or (
        y and all(isinstance(v, str) for v in y)
    )
    if horizontal:
        pairs = [(str(n), round(_num(v), 2)) for n, v in zip(y, x)]
    else:
        pairs = [(str(c), round(_num(v), 2)) for c, v in zip(x, y)]
    if not pairs:
        return _empty_option("当前数据集无利润字段")
    pairs.sort(key=lambda p: p[1])
    return {
        "textStyle": {"fontFamily": _FONT},
        "tooltip": _tooltip("axis", {"axisPointer": {"type": "shadow"}}),
        "grid": {"left": 8, "right": 28, "top": 10, "bottom": 8, "containLabel": True},
        "xAxis": {
            "type": "value",
            "splitLine": {"lineStyle": {"color": _GRID}},
            "axisLabel": {"color": _MUTED, "fontSize": 11},
        },
        "yAxis": {
            "type": "category", "data": [p[0] for p in pairs],
            "axisLine": {"lineStyle": {"color": _AXIS}}, "axisTick": {"show": False},
            "axisLabel": {"color": _INK_2, "fontSize": 11.5},
        },
        "series": [{
            "name": "毛利",
            "type": "bar", "data": [p[1] for p in pairs], "barMaxWidth": 14,
            "itemStyle": {"color": "#059669", "borderRadius": [0, 4, 4, 0]},
        }],
    }


# ═══════════════════════════════════════════════════════════
# KPI 卡片
# ═══════════════════════════════════════════════════════════

_KPI_ORDER = ("orders", "sales", "customers", "categories", "return_rate", "profit")

_KPI_LABELS = {
    "orders": "总订单",
    "sales": "总销售额",
    "customers": "客户数",
    "categories": "品类数",
    "return_rate": "退货率",
    "profit": "总利润",
}


def _kpi_display(spec) -> str:
    """把口径层给的原始数值格式化成卡片文案。"""
    kind = (spec or {}).get("kind")
    value = _num((spec or {}).get("value"))
    if kind == "int":
        return f"{int(round(value)):,}"
    if kind == "money":
        return _fmt_money(value)
    if kind == "pct":
        return f"{value:.2f}%"
    return f"{value:,}"


def _legacy_kpis(df, rfm_df):
    """回退路径：指标层不可用时沿用订单级 CSV 的估算值。"""
    if df is None or len(df) == 0:
        return []
    total_orders = int(df["order_id"].nunique()) if "order_id" in df.columns else len(df)
    total_sales = float(df["total_amount"].sum()) if "total_amount" in df.columns else 0.0
    if rfm_df is not None and len(rfm_df) > 0:
        customers = int(len(rfm_df))
    elif "customer_id" in df.columns:
        customers = int(df["customer_id"].nunique())
    else:
        customers = 0
    cats = int(df["category"].nunique()) if "category" in df.columns else 0
    rr = 0.0
    if "returned" in df.columns:
        try:
            _ret = pd.to_numeric(df["returned"], errors="coerce")
            if _ret.notna().any():
                rr = float(_ret.fillna(0).mean() * 100)
        except Exception:
            rr = 0.0
    profit_val = "—"
    if "profit_margin" in df.columns and df["profit_margin"].notna().any():
        pv = float(df["profit_margin"].sum())
        if abs(pv) > 1e-9:
            profit_val = _fmt_money(pv)
    return [
        {"slot": "orders", "label": "总订单", "value": f"{total_orders:,}", "note": "累计成交订单"},
        {"slot": "sales", "label": "总销售额", "value": _fmt_money(total_sales), "note": "累计成交金额"},
        {"slot": "customers", "label": "客户数", "value": f"{customers:,}", "note": "有交易客户"},
        {"slot": "categories", "label": "品类数", "value": f"{cats}", "note": "在售商品品类"},
        {"slot": "return_rate", "label": "退货率", "value": f"{rr:.1f}%", "note": "整体退货比例"},
        {"slot": "profit", "label": "总利润", "value": profit_val, "note": "累计毛利"},
    ]


def _kpis(df, rfm_df, governed=None):
    """组装 KPI 卡片。"""
    cards = _legacy_kpis(df, rfm_df)
    if not cards and governed:
        cards = [
            {"slot": slot, "label": _KPI_LABELS[slot], "value": "—", "note": ""}
            for slot in _KPI_ORDER
        ]
    by_slot = {card["slot"]: card for card in cards}
    for slot, spec in (governed or {}).items():
        card = by_slot.get(slot)
        if card is None:
            continue
        card["value"] = _kpi_display(spec)
        if spec.get("note"):
            card["note"] = spec["note"]
    return [by_slot[slot] for slot in _KPI_ORDER if slot in by_slot]


# ═══════════════════════════════════════════════════════════
# 对外入口
# ═══════════════════════════════════════════════════════════

def build_payload(
    charts,
    df=None,
    rfm_df=None,
    status: str = "",
    footnote: str = "",
    governed_kpis=None,
    subtitle: str = "",
) -> str:
    """把 charts dict + 数据帧转成前端 JSON 字符串。"""
    charts = charts or {}
    payload = {
        "status": status or "",
        "subtitle": subtitle or SUBTITLE,
        "footnote": footnote or "",
        "kpis": _kpis(df, rfm_df, governed_kpis),
        "charts": {
            "trend": _trend_option(charts.get("sales_trend")),
            "pie": _pie_option(charts.get("category_pie")),
            "region": _region_option(charts.get("region_bar")),
            "rfm": _rfm_option(charts.get("rfm_scatter")),
            "return": _return_option(charts.get("return_rate")),
            "profit": _profit_option(charts.get("profit")),
            "feature": _feature_option(charts.get("feature_importance")),
        },
    }
    return json.dumps(payload, ensure_ascii=False)


MARKUP = """
<div class="ovd">
  <div class="ovd-bar">
    <div class="ovd-sub" data-sub>全店销售、客户与商品结构一屏掌握</div>
    <div class="ovd-status" data-status>—</div>
  </div>
  <div class="ovd-kpis" data-kpis></div>
  <div class="ovd-note" data-note></div>
  <div class="ovd-grid ovd-grid-main">
    <div class="ovd-card">
      <div class="ovd-card-head"><span class="ovd-card-h">销售额趋势</span><span class="ovd-card-meta">月度成交额与 3 月均线</span></div>
      <div class="ovd-chart" data-chart="trend"><div class="ovd-skeleton">正在载入图表…</div></div>
    </div>
    <div class="ovd-card">
      <div class="ovd-card-head"><span class="ovd-card-h">品类销售占比</span><span class="ovd-card-meta">GMV 结构</span></div>
      <div class="ovd-chart" data-chart="pie"><div class="ovd-skeleton">正在载入图表…</div></div>
    </div>
  </div>
  <div class="ovd-grid">
    <div class="ovd-card">
      <div class="ovd-card-head"><span class="ovd-card-h">地区销售分析</span><span class="ovd-card-meta">按地区销售额排序</span></div>
      <div class="ovd-chart" data-chart="region"><div class="ovd-skeleton">正在载入图表…</div></div>
    </div>
    <div class="ovd-card">
      <div class="ovd-card-head"><span class="ovd-card-h">RFM 客户分群</span><span class="ovd-card-meta">最近购买间隔 × 消费金额</span></div>
      <div class="ovd-chart" data-chart="rfm"><div class="ovd-skeleton">正在载入图表…</div></div>
    </div>
    <div class="ovd-card">
      <div class="ovd-card-head"><span class="ovd-card-h">退货率分析</span><span class="ovd-card-meta">红色标记 ≥10% 警戒线</span></div>
      <div class="ovd-chart" data-chart="return"><div class="ovd-skeleton">正在载入图表…</div></div>
    </div>
    <div class="ovd-card">
      <div class="ovd-card-head"><span class="ovd-card-h">利润分析</span><span class="ovd-card-meta">品类毛利表现</span></div>
      <div class="ovd-chart" data-chart="profit"><div class="ovd-skeleton">正在载入图表…</div></div>
    </div>
  </div>
  <div class="ovd-grid ovd-grid-1">
    <div class="ovd-card">
      <div class="ovd-card-head"><span class="ovd-card-h">特征重要性（Top 10）</span><span class="ovd-card-meta">销售预测模型特征贡献度</span></div>
      <div class="ovd-chart" data-chart="feature"><div class="ovd-skeleton">正在载入图表…</div></div>
    </div>
  </div>
  <script type="application/json" class="ovd-data">${value}</script>
</div>
"""

CSS = """
.ovd {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif;
  color: #0f172a;
  padding: 0;
}
.ovd-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 16px;
  margin-bottom: 14px;
}
.ovd-sub {
  font-size: 12.5px;
  color: #64748b;
  line-height: 1.5;
}
.ovd-status {
  font-size: 11.5px;
  color: #475569;
  background: #ffffff;
  border: 1px solid #e5e7eb;
  border-radius: 999px;
  padding: 4px 10px;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.ovd-kpis {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 12px;
}
.ovd-kpi {
  background: #ffffff;
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  padding: 14px 16px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
  transition: border-color 150ms cubic-bezier(0.22, 1, 0.36, 1);
  min-width: 0;
}
@media (hover: hover) and (pointer: fine) {
  .ovd-kpi:hover {
    border-color: #cbd5e1;
  }
}
.ovd-kpi.is-emphasis {
  border-top: 2px solid #1d4ed8;
  padding-top: 13px;
}
.ovd-kpi-label {
  font-size: 12px;
  font-weight: 500;
  color: #64748b;
}
.ovd-kpi-value {
  font-size: 22px;
  font-weight: 700;
  color: #0f172a;
  letter-spacing: -0.02em;
  line-height: 1.25;
  margin-top: 6px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.ovd-kpi-note {
  font-size: 11.5px;
  color: #6b7280;
  margin-top: 5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.ovd-note {
  font-size: 11.5px;
  color: #64748b;
  line-height: 1.6;
  margin-top: 10px;
  padding: 8px 12px;
  background: #ffffff;
  border: 1px solid #e5e7eb;
  border-radius: 8px;
}
.ovd-note:empty {
  display: none;
}
.ovd-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
  margin-top: 16px;
}
.ovd-grid-main {
  grid-template-columns: 1.85fr 1fr;
}
.ovd-grid-1 {
  grid-template-columns: 1fr;
}
.ovd-card {
  background: #ffffff;
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  padding: 16px 18px 10px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
  min-width: 0;
  transition: border-color 150ms cubic-bezier(0.22, 1, 0.36, 1);
}
@media (hover: hover) and (pointer: fine) {
  .ovd-card:hover {
    border-color: #cbd5e1;
  }
}
.ovd-card-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.ovd-card-h {
  font-size: 14px;
  font-weight: 600;
  color: #0f172a;
}
.ovd-card-meta {
  font-size: 11.5px;
  color: #64748b;
}
.ovd-chart {
  width: 100%;
  height: 300px;
  position: relative;
}
.ovd-skeleton {
  width: 100%;
  height: 100%;
  border-radius: 8px;
  background: #f8fafc;
  border: 1px dashed #e2e8f0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12.5px;
  color: #64748b;
}
.ovd-error {
  width: 100%;
  height: 100%;
  border-radius: 8px;
  background: #fef2f2;
  border: 1px solid #fecaca;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 16px;
  text-align: center;
  font-size: 12.5px;
  color: #b91c1c;
}
.ovd-retry-btn {
  padding: 5px 12px;
  border-radius: 6px;
  border: 1px solid #fca5a5;
  background: #ffffff;
  color: #b91c1c;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
}
.ovd-retry-btn:hover {
  background: #fee2e2;
}

@media (max-width: 1180px) {
  .ovd-kpis { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .ovd-grid-main { grid-template-columns: 1fr; }
}
@media (max-width: 900px) {
  .ovd-grid { grid-template-columns: 1fr; }
}
@media (max-width: 640px) {
  .ovd-kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .ovd-kpi { padding: 12px 13px; }
  .ovd-kpi-value { font-size: 19px; }
  .ovd-card { padding: 14px 14px 8px; }
  .ovd-chart { height: 260px; }
  .ovd-status { white-space: normal; border-radius: 8px; }
}
"""

JS = """
(function () {
  if (element.__ovdBooted) { return; }
  element.__ovdBooted = true;

  var CHART_NAMES = ['trend', 'pie', 'region', 'rfm', 'return', 'profit', 'feature'];
  var CDNS = __OVD_CDNS__;
  var lastSeen = null;
  var loading = false;
  var waiters = [];
  var ro = null;

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
    });
  }
  function rawData() {
    var el = element.querySelector('.ovd-data');
    if (el) { return el.textContent; }
    return (props && props.value) || '{}';
  }
  function parsedData() {
    try { return JSON.parse(rawData()); } catch (e) { return {}; }
  }
  function chartEl(name) { return element.querySelector('[data-chart="' + name + '"]'); }

  function showChartError() {
    CHART_NAMES.forEach(function (name) {
      var dom = chartEl(name);
      if (!dom) { return; }
      dom.innerHTML =
        '<div class="ovd-error">' +
        '<span>图表库暂未加载成功，请检查网络或重试</span>' +
        '<button type="button" class="ovd-retry-btn" data-ovd-retry>重新加载图表</button>' +
        '</div>';
    });
  }

  function ensureEcharts(cb, forceRetry) {
    if (typeof echarts !== 'undefined') { cb(); return; }
    waiters.push(cb);
    if (loading && !forceRetry) { return; }
    loading = true;
    var idx = 0;
    (function next() {
      if (typeof echarts !== 'undefined') {
        loading = false;
        waiters.splice(0).forEach(function (fn) { try { fn(); } catch (e) {} });
        return;
      }
      if (idx >= CDNS.length) {
        loading = false;
        waiters.length = 0;
        showChartError();
        return;
      }
      var s = document.createElement('script');
      s.async = true;
      s.src = CDNS[idx++];
      s.onload = function () {
        if (typeof echarts === 'undefined') { next(); } else { loading = false; next(); }
      };
      s.onerror = function () { next(); };
      document.head.appendChild(s);
    })();
  }

  function paintKpis(data) {
    var statusEl = element.querySelector('[data-status]');
    if (statusEl) { statusEl.textContent = data.status || ''; }
    var subEl = element.querySelector('[data-sub]');
    if (subEl && data.subtitle) { subEl.textContent = data.subtitle; }
    var noteEl = element.querySelector('[data-note]');
    if (noteEl) { noteEl.textContent = data.footnote || ''; }
    var kpiEl = element.querySelector('[data-kpis]');
    if (!kpiEl) { return; }
    var kpis = data.kpis || [];
    kpiEl.innerHTML = kpis.map(function (k) {
      var cls = (k.slot === 'sales' || k.slot === 'profit') ? 'ovd-kpi is-emphasis' : 'ovd-kpi';
      return '<div class="' + cls + '">' +
        '<div class="ovd-kpi-label">' + esc(k.label) + '</div>' +
        '<div class="ovd-kpi-value" title="' + esc(k.value) + '">' + esc(k.value) + '</div>' +
        '<div class="ovd-kpi-note" title="' + esc(k.note) + '">' + esc(k.note) + '</div>' +
        '</div>';
    }).join('');
  }

  function adaptOption(name, opt) {
    if (!opt || name !== 'pie') { return opt; }
    var dom = chartEl('pie');
    var narrow = dom && dom.clientWidth > 0 && dom.clientWidth < 380;
    var cloned = JSON.parse(JSON.stringify(opt));
    if (narrow && cloned.legend && cloned.series && cloned.series[0]) {
      cloned.legend.orient = 'horizontal';
      cloned.legend.bottom = 0;
      cloned.legend.top = 'auto';
      cloned.legend.right = 'auto';
      cloned.legend.left = 'center';
      cloned.series[0].center = ['50%', '42%'];
      cloned.series[0].radius = ['42%', '64%'];
    }
    return cloned;
  }

  function paintCharts(data) {
    var charts = data.charts || {};
    CHART_NAMES.forEach(function (name) {
      var dom = chartEl(name);
      if (!dom) { return; }
      try {
        var old = echarts.getInstanceByDom(dom);
        if (old) { old.dispose(); }
        dom.innerHTML = '';
        var inst = echarts.init(dom, null, { renderer: 'canvas' });
        inst.setOption(adaptOption(name, charts[name] || {}));
      } catch (e) { console.warn('chart "' + name + '" 渲染失败', e); }
    });
  }

  function resizeAll() {
    if (typeof echarts === 'undefined') { return; }
    CHART_NAMES.forEach(function (name) {
      var dom = chartEl(name);
      if (!dom || dom.clientWidth === 0) { return; }
      var inst = echarts.getInstanceByDom(dom);
      if (inst) { inst.resize(); }
    });
  }

  function paint() {
    var data = parsedData();
    paintKpis(data);
    ensureEcharts(function () { paintCharts(parsedData()); }, false);
  }

  element.addEventListener('click', function (e) {
    if (e.target && e.target.closest && e.target.closest('[data-ovd-retry]')) {
      CHART_NAMES.forEach(function (name) {
        var dom = chartEl(name);
        if (dom) { dom.innerHTML = '<div class="ovd-skeleton">正在重试载入图表…</div>'; }
      });
      ensureEcharts(function () { paintCharts(parsedData()); }, true);
    }
  });

  function start() {
    lastSeen = rawData();
    paint();
    if (typeof watch === 'function') {
      watch('value', function () {
        var now = rawData();
        if (now === lastSeen) { return; }
        lastSeen = now;
        paint();
      });
    }
    if (typeof ResizeObserver !== 'undefined') {
      try {
        var rafId = null;
        ro = new ResizeObserver(function () {
          if (rafId) { cancelAnimationFrame(rafId); }
          rafId = requestAnimationFrame(function () {
            rafId = null;
            resizeAll();
          });
        });
        var root = element.querySelector('.ovd');
        if (root) { ro.observe(root); }
      } catch (e) {}
    }
  }

  if (window.requestAnimationFrame) {
    requestAnimationFrame(function () { setTimeout(start, 0); });
  } else {
    setTimeout(start, 30);
  }

  window.addEventListener('resize', resizeAll);
})();
"""

JS = JS.replace("__OVD_CDNS__", json.dumps(list(ECHARTS_CDNS)))

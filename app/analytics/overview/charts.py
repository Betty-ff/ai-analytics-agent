"""经营总览 5 场景 Plotly 图表构建器。"""
from __future__ import annotations

from typing import Any

import plotly.graph_objects as go

def _empty_fig(title: str) -> go.Figure:
    fig = go.Figure()
    fig.update_layout(
        title=title,
        height=300,
        paper_bgcolor="white",
        plot_bgcolor="white",
        margin=dict(l=20, r=20, t=42, b=20),
        annotations=[dict(text="当前筛选条件下暂无数据", showarrow=False, font=dict(color="#94a3b8", size=13))],
        xaxis=dict(visible=False),
        yaxis=dict(visible=False),
    )
    return fig


def build_scene_charts(res: Mapping[str, Any]) -> dict[str, go.Figure]:
    """为 5 大场景分类视图生成联动 Plotly 图表，全部与表格使用同一份 query_overview_scenes 结果。"""
    palette = ["#1d4ed8", "#0284c7", "#0f766e", "#d97706", "#4f466e", "#64748b", "#059669", "#7c3aed"]

    # 1. 经营总览：时间序列趋势（柱：GMV，折线：有效订单数）
    trend = res.get("trend") or []
    if trend:
        xs = [r[0] for r in trend]
        orders = [r[1] for r in trend]
        gmv = [r[2] for r in trend]
        trend_fig = go.Figure()
        trend_fig.add_trace(go.Bar(x=xs, y=gmv, name="GMV (¥)", marker_color="#1d4ed8", yaxis="y1"))
        trend_fig.add_trace(go.Scatter(x=xs, y=orders, name="有效订单数", mode="lines+markers", line=dict(color="#d97706", width=2), yaxis="y2"))
        trend_fig.update_layout(
            title=f"GMV 与有效订单趋势（粒度：{res.get('time_grain', 'month')}）",
            height=340,
            paper_bgcolor="white",
            plot_bgcolor="white",
            margin=dict(l=48, r=48, t=44, b=40),
            legend=dict(orientation="h", y=1.08, x=1, xanchor="right"),
            yaxis=dict(title="GMV (¥)", gridcolor="#f1f5f9"),
            yaxis2=dict(title="订单数", overlaying="y", side="right", showgrid=False),
        )
    else:
        trend_fig = _empty_fig("GMV 与有效订单趋势")

    # 2. 渠道与城市：渠道环形图 + 城市水平柱状图
    by_ch = res.get("by_channel") or []
    if by_ch:
        ch_fig = go.Figure(
            go.Pie(
                labels=[r[0] for r in by_ch],
                values=[r[2] for r in by_ch],
                hole=0.48,
                marker=dict(colors=palette),
                textinfo="label+percent",
            )
        )
        ch_fig.update_layout(title="各渠道 GMV 占比", height=320, paper_bgcolor="white", margin=dict(l=16, r=16, t=44, b=16))
    else:
        ch_fig = _empty_fig("各渠道 GMV 占比")

    by_city = res.get("by_city") or []
    if by_city:
        city_rev = list(reversed(by_city))
        max_city_x = max((float(r[2] or 0.0) for r in city_rev), default=0.0)
        city_fig = go.Figure(
            go.Bar(
                y=[r[0] for r in city_rev],
                x=[r[2] for r in city_rev],
                orientation="h",
                marker_color="#0284c7",
                text=[f"¥{r[2]:,.0f} ({r[4]}%)" for r in city_rev],
                textposition="outside",
                cliponaxis=False,
            )
        )
        city_fig.update_layout(
            title="各城市/地区 GMV 排行",
            height=320,
            paper_bgcolor="white",
            plot_bgcolor="white",
            margin=dict(l=88, r=120, t=44, b=28),
            xaxis=dict(gridcolor="#f1f5f9", automargin=True, range=[0, max_city_x * 1.32] if max_city_x else None),
            yaxis=dict(automargin=True),
        )
    else:
        city_fig = _empty_fig("各城市/地区 GMV 排行")

    # 3. 商品与类目：品类柱状图 + TOP 20 商品水平排行
    by_cat = res.get("by_category") or []
    if by_cat:
        max_cat_y = max((float(r[2] or 0.0) for r in by_cat), default=0.0)
        cat_fig = go.Figure(
            go.Bar(
                x=[r[0] for r in by_cat],
                y=[r[2] for r in by_cat],
                marker_color="#0f766e",
                text=[f"{r[3]}%" for r in by_cat],
                textposition="outside",
                cliponaxis=False,
            )
        )
        cat_fig.update_layout(
            title="各品类 GMV 与占比",
            height=320,
            paper_bgcolor="white",
            plot_bgcolor="white",
            margin=dict(l=52, r=28, t=48, b=36),
            yaxis=dict(gridcolor="#f1f5f9", automargin=True, range=[0, max_cat_y * 1.18] if max_cat_y else None),
        )
    else:
        cat_fig = _empty_fig("各品类 GMV 与占比")

    prods = res.get("drill_products") or []
    if prods:
        top_p = list(reversed(prods[:15]))
        max_prod_x = max((float(r[3] or 0.0) for r in top_p), default=0.0)
        prod_fig = go.Figure(
            go.Bar(
                y=[r[0] for r in top_p],
                x=[r[3] for r in top_p],
                orientation="h",
                marker_color="#4f46e5",
                text=[f"¥{r[3]:,.0f}" for r in top_p],
                textposition="outside",
                cliponaxis=False,
            )
        )
        prod_fig.update_layout(
            title="商品下钻 TOP 15 GMV 排行",
            height=380,
            paper_bgcolor="white",
            plot_bgcolor="white",
            margin=dict(l=120, r=96, t=44, b=28),
            xaxis=dict(gridcolor="#f1f5f9", automargin=True, range=[0, max_prod_x * 1.26] if max_prod_x else None),
            yaxis=dict(automargin=True),
        )
    else:
        prod_fig = _empty_fig("商品下钻 TOP 15 GMV 排行")

    # 4. 客户与 RFM：RFM 占比环形图 + 获客渠道柱状图
    by_rfm = res.get("by_rfm") or []
    if by_rfm:
        rfm_fig = go.Figure(
            go.Pie(
                labels=[r[0] for r in by_rfm],
                values=[r[1] for r in by_rfm],
                hole=0.45,
                marker=dict(colors=palette),
                textinfo="label+percent",
            )
        )
        rfm_fig.update_layout(title="RFM 客户分群占比（全量基线）", height=320, paper_bgcolor="white", margin=dict(l=16, r=16, t=44, b=16))
    else:
        rfm_fig = _empty_fig("RFM 客户分群占比")

    by_acq = res.get("by_acq_channel") or []
    if by_acq:
        max_acq_y = max((float(r[1] or 0.0) for r in by_acq), default=0.0)
        acq_fig = go.Figure(
            go.Bar(
                x=[r[0] for r in by_acq],
                y=[r[1] for r in by_acq],
                marker_color="#059669",
                text=[f"{r[1]:,}" for r in by_acq],
                textposition="outside",
                cliponaxis=False,
            )
        )
        acq_fig.update_layout(
            title="下单客户首次获客渠道分布",
            height=320,
            paper_bgcolor="white",
            plot_bgcolor="white",
            margin=dict(l=48, r=24, t=48, b=36),
            yaxis=dict(gridcolor="#f1f5f9", automargin=True, range=[0, max_acq_y * 1.18] if max_acq_y else None),
        )
    else:
        acq_fig = _empty_fig("下单客户首次获客渠道分布")

    # 5. 退货与服务：品类退货率+退款额双轴图 + 退货原因水平条形图
    by_cr = res.get("by_cat_return") or []
    if by_cr:
        cr_fig = go.Figure()
        cr_fig.add_trace(go.Bar(x=[r[0] for r in by_cr], y=[r[3] for r in by_cr], name="退货率 (%)", marker_color="#dc2626", yaxis="y1"))
        cr_fig.add_trace(go.Scatter(x=[r[0] for r in by_cr], y=[r[4] for r in by_cr], name="退款金额 (¥)", mode="lines+markers", line=dict(color="#334155", width=2), yaxis="y2"))
        cr_fig.update_layout(
            title="各品类退货率（与问数同口径）与退款额",
            height=330,
            paper_bgcolor="white",
            plot_bgcolor="white",
            margin=dict(l=48, r=48, t=44, b=36),
            legend=dict(orientation="h", y=1.08, x=1, xanchor="right"),
            yaxis=dict(title="退货率 (%)", gridcolor="#f1f5f9"),
            yaxis2=dict(title="退款额 (¥)", overlaying="y", side="right", showgrid=False),
        )
    else:
        cr_fig = _empty_fig("各品类退货率与退款额")

    by_rr = res.get("by_return_reason") or []
    if by_rr:
        rr_rev = list(reversed(by_rr))
        max_rr_x = max((float(r[1] or 0.0) for r in rr_rev), default=0.0)
        rr_fig = go.Figure(
            go.Bar(
                y=[r[0] for r in rr_rev],
                x=[r[1] for r in rr_rev],
                orientation="h",
                marker_color="#d97706",
                text=[f"{r[1]} 次 (¥{r[2]:,.0f})" for r in rr_rev],
                textposition="outside",
                cliponaxis=False,
            )
        )
        rr_fig.update_layout(
            title="退货原因分布",
            height=330,
            paper_bgcolor="white",
            plot_bgcolor="white",
            margin=dict(l=120, r=128, t=44, b=28),
            xaxis=dict(gridcolor="#f1f5f9", automargin=True, range=[0, max_rr_x * 1.36] if max_rr_x else None),
            yaxis=dict(automargin=True),
        )
    else:
        rr_fig = _empty_fig("退货原因分布")

    return {
        "trend": trend_fig,
        "channel": ch_fig,
        "city": city_fig,
        "category": cat_fig,
        "product": prod_fig,
        "rfm": rfm_fig,
        "acq": acq_fig,
        "cat_return": cr_fig,
        "return_reason": rr_fig,
    }

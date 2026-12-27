"""诊断报告图表生成器：把诊断工作流的确定性结构化数据渲染成 Plotly 图表。

设计要点：
    - 图表数据来自诊断 SQL 的确定性结果（``result["charts"]``），不是 LLM 生成，
      遵循「确定性工作归代码」原则；
    - 图表类型固定：趋势 = 折线图、对比 / 归因 = 柱状图（对比横向、归因竖向）；
    - 复用 :mod:`visualization_module` 的配色主题（COLORS / CATEGORY_COLORS /
      COMMON_LAYOUT），保证与「经营总览」标签页视觉一致。

图表规格（chart spec）由 :mod:`sql_rag.diagnosis` 的 format 函数写入，字段：
    - ``kind``：``"line"`` / ``"bar"`` / ``"barh"``；
    - ``title``：图标题；
    - ``labels``：类别标签（line 为月份、bar 为 x 轴类别、barh 为 y 轴类别）；
    - ``values``：数值序列（已换算成人类可读单位，如元 / 件 / 百分比数值）；
    - ``x_title`` / ``y_title``：坐标轴标题；
    - ``value_fmt``（可选）：hover 数值格式化，默认 ``",.0f"``。
"""
from __future__ import annotations

import base64
import re
from collections.abc import Mapping
from typing import Any

import plotly.graph_objects as go

from app.analytics.visualization_module import CATEGORY_COLORS, COLORS, COMMON_LAYOUT

# 匹配 markdown 内嵌的 data URI 图片（``![alt](data:image/...)``）。
_DATA_URI_IMAGE = re.compile(r"!\[[^\]]*\]\(data:image/[^)]*\)")


def _empty_figure(title: str, message: str = "暂无数据") -> go.Figure:
    """数据为空时返回一张带提示的空图，避免前端报错。"""
    fig = go.Figure()
    fig.add_annotation(
        text=message,
        x=0.5,
        y=0.5,
        showarrow=False,
        font=dict(size=14, color="#9aa5b4"),
    )
    fig.update_layout(**COMMON_LAYOUT, title=title)
    return fig


def render_chart(spec: Mapping[str, Any]) -> go.Figure:
    """把单个图表规格渲染成 plotly figure。

    空数据 / 缺字段时不抛异常，降级为带提示的空图。
    """
    kind = spec.get("kind", "bar")
    title = str(spec.get("title", ""))
    labels = [str(x) for x in spec.get("labels", [])]
    values = [float(v) for v in spec.get("values", [])]
    x_title = str(spec.get("x_title", ""))
    y_title = str(spec.get("y_title", ""))
    value_fmt = str(spec.get("value_fmt", ",.0f"))
    value_suffix = str(spec.get("value_suffix", ""))

    if not labels or not values:
        return _empty_figure(title)

    color = COLORS.get("primary", "#1a73e8")
    fig = go.Figure()

    if kind == "line":
        fig.add_trace(go.Scatter(
            x=labels,
            y=values,
            mode="lines+markers",
            line=dict(color=color, width=2.5),
            marker=dict(size=6, color=color),
            hovertemplate=f"%{{x}}<br>%{{y:{value_fmt}}}{value_suffix}<extra></extra>",
        ))
        fig.update_layout(xaxis=dict(type="category", tickangle=-45))
    elif kind == "barh":
        palette = [
            CATEGORY_COLORS[i % len(CATEGORY_COLORS)]
            for i in range(len(labels))
        ]
        fig.add_trace(go.Bar(
            x=values,
            y=labels,
            orientation="h",
            marker_color=palette,
            opacity=0.85,
            text=[f"{v:{value_fmt}}{value_suffix}" for v in values],
            textposition="outside",
            textfont=dict(size=11),
            cliponaxis=False,
            hovertemplate=f"%{{y}}<br>%{{x:{value_fmt}}}{value_suffix}<extra></extra>",
        ))
    else:  # bar
        fig.add_trace(go.Bar(
            x=labels,
            y=values,
            marker_color=color,
            opacity=0.85,
            text=[f"{v:{value_fmt}}{value_suffix}" for v in values],
            textposition="outside",
            textfont=dict(size=11),
            cliponaxis=False,
            hovertemplate=f"%{{x}}<br>%{{y:{value_fmt}}}{value_suffix}<extra></extra>",
        ))

    fig.update_layout(
        **COMMON_LAYOUT,
        title=title,
        xaxis_title=x_title,
        yaxis_title=y_title,
        showlegend=False,
    )
    fig.update_xaxes(showgrid=True, gridcolor="#f0f2f6")
    fig.update_yaxes(showgrid=False)
    return fig


def render_diagnosis_charts(result: Mapping[str, Any]) -> list[go.Figure]:
    """把诊断结果的 ``charts`` 字段渲染成 figure 列表。

    兼容无 ``charts`` 字段的旧结果：返回空列表。
    """
    specs = result.get("charts", [])
    if not specs:
        return []
    return [render_chart(spec) for spec in specs]


def _figure_to_base64_png(
    fig: go.Figure,
    *,
    width: int = 720,
    height: int = 360,
    scale: float = 1.5,
) -> str | None:
    """把 figure 用 kaleido 渲染成 PNG，返回 base64 字符串；失败返回 None。"""
    try:
        # 透明背景（COMMON_LAYOUT 的 rgba(0,0,0,0)）在 kaleido 导 PNG 时
        # 会被渲染成黑色，导致深色文字对比度不足；导出前强制白底保证可读性。
        fig.update_layout(
            paper_bgcolor="#ffffff",
            plot_bgcolor="#ffffff",
        )
        img_bytes = fig.to_image(
            format="png",
            width=width,
            height=height,
            scale=scale,
        )
        return base64.b64encode(img_bytes).decode("ascii")
    except Exception:
        return None


def charts_as_markdown(
    result: Mapping[str, Any],
    *,
    width: int = 720,
    height: int = 360,
    scale: float = 1.5,
) -> str:
    """把诊断结果的图表渲染成 base64 PNG 嵌入的 markdown 图片片段。

    图片以 data URI 形式内嵌，answer 仍为纯字符串。图在最终回答确定后
    （:func:`agent.finalize_answer` 之后）注入，不经过 LLM 转述，避免
    base64 被模型破坏。返回空串表示没有可用的图表。
    """
    figures = render_diagnosis_charts(result)
    parts: list[str] = []
    for fig in figures:
        data = _figure_to_base64_png(fig, width=width, height=height, scale=scale)
        if not data:
            continue
        title = (fig.layout.title.text or "图表").replace("\n", " ").strip()
        parts.append(f"![{title}](data:image/png;base64,{data})")
    return "\n\n".join(parts)


def strip_chart_images(text: str) -> str:
    """剥离 markdown 里内嵌的 base64 图表，返回纯文本。

    图表是为前端渲染服务的，不应进入「阅读文本」的下游（如 LLM-as-a-Judge、
    日志摘要）。评测时先剥掉图再评分，既避免 base64 撑爆 Judge 的 context，
    也让评分只聚焦文字质量、不因图表注入而波动。
    """
    if not text:
        return ""
    return _DATA_URI_IMAGE.sub("", text).strip()

"""
可视化图表模块 — 基于 Plotly 的 Power BI 风格交互式图表
供 Gradio 可视化面板和报告生成使用

图表清单：
  ① 销售额趋势折线图 (按月/周)
  ② 品类销售占比饼图
  ③ 地区销售柱状图
  ④ RFM 客户分群 3D 散点图
  ⑤ 退货率分组柱状图
  ⑥ 特征重要性横向条形图
  ⑦ 利润分析柱状图
  ⑧ 数据概览卡片 (HTML)
"""
import os
import json
import warnings
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
from app.analytics.auto_pipeline import profit_is_available

warnings.filterwarnings("ignore")

# ═══════════════════════════════════════════════════════════
# 主题色彩（Power BI 风格）
# ═══════════════════════════════════════════════════════════

COLORS = {
    "primary": "#1a73e8",
    "secondary": "#34a853",
    "warning": "#fbbc04",
    "danger": "#ea4335",
    "purple": "#9334e6",
    "teal": "#0097a7",
    "pink": "#e91e63",
    "orange": "#ff6d00",
}

# 品类配色序列
CATEGORY_COLORS = [
    "#1a73e8", "#34a853", "#fbbc04", "#ea4335",
    "#9334e6", "#0097a7", "#e91e63", "#ff6d00",
    "#00bfa5", "#546e7a", "#8d6e63", "#7c4dff",
]

# RFM 分群配色
RFM_COLORS = {
    "高价值客户": "#34a853",
    "潜力客户": "#1a73e8",
    "一般客户": "#fbbc04",
    "流失风险客户": "#ea4335",
}

# Plotly 全局模板
PLOT_TEMPLATE = "plotly_white"

# 通用布局配置
COMMON_LAYOUT = dict(
    template=PLOT_TEMPLATE,
    margin=dict(l=20, r=20, t=45, b=20),
    font=dict(family="Microsoft YaHei, SimHei, Arial, sans-serif", size=12),
    hovermode="closest",
    legend=dict(
        orientation="h",
        yanchor="bottom",
        y=1.02,
        xanchor="right",
        x=1,
        font=dict(size=11),
    ),
    paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor="rgba(0,0,0,0)",
)


def _load_data(data_dir: str = None, db_path: str = None):
    """
    加载可视化所需数据

    Args:
        data_dir: 数据目录，默认使用 config.get_artifacts_dir()
        db_path: 可选，显式指定业务数据库路径（多租户隔离）

    Returns:
        (df, rfm_df, column_map, feature_names, sales_model)
        任一为 None 表示该数据不可用
    """
    if data_dir is None:
        from app import config
        data_dir = config.get_artifacts_dir()

    df = None
    rfm_df = None
    column_map = {}
    feature_names = None
    sales_model = None

    # 清洗数据
    cleaned_path = os.path.join(data_dir, "预处理结果.csv")
    if os.path.exists(cleaned_path):
        try:
            df = pd.read_csv(cleaned_path)
            if "order_date" in df.columns or "_order_date_parsed" in df.columns:
                date_col = "_order_date_parsed" if "_order_date_parsed" in df.columns else "order_date"
                df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
        except Exception:
            pass

    # 退货标识统一成 0/1，兼容 "是/否"、"True/False"、"yes/no" 等文本
    if df is not None and "returned" in df.columns:
        try:
            if not pd.api.types.is_numeric_dtype(df["returned"]):
                _s = df["returned"].astype(str).str.strip().str.lower()
                _mapping = {"是": 1, "否": 0, "true": 1, "false": 0, "yes": 1, "no": 0,
                            "y": 1, "n": 0, "1": 1, "0": 0, "1.0": 1, "0.0": 0}
                _mapped = _s.map(_mapping)
                if _mapped.notna().all():
                    df["returned"] = _mapped.astype(int)
                else:
                    df["returned"] = pd.to_numeric(df["returned"], errors="coerce").fillna(0).astype(int)
        except Exception:
            pass

    # 报告/图表口径对齐：内置 5 表数据按 order_id 合并有效订单 GMV 与毛利
    if df is not None:
        try:
            from app.core.governed_data import enrich_governed_order_frame
            df = enrich_governed_order_frame(df, db_path=db_path)
        except Exception:
            pass

    # RFM 分群
    rfm_path = os.path.join(data_dir, "customer_segments.csv")
    if os.path.exists(rfm_path):
        try:
            rfm_df = pd.read_csv(rfm_path)
        except Exception:
            pass

    # 列名映射
    map_path = os.path.join(data_dir, "column_mapping.json")
    if os.path.exists(map_path):
        try:
            with open(map_path, "r", encoding="utf-8") as f:
                column_map = json.load(f)
        except Exception:
            pass

    # 特征名称
    fn_path = os.path.join(data_dir, "feature_names.pkl")
    if os.path.exists(fn_path):
        try:
            import joblib
            feature_names = joblib.load(fn_path)
        except Exception:
            pass

    # 销售模型
    sm_path = os.path.join(data_dir, "sales_predictor.pkl")
    if os.path.exists(sm_path):
        try:
            import joblib
            sales_model = joblib.load(sm_path)
        except Exception:
            pass

    return df, rfm_df, column_map, feature_names, sales_model


def _resolve_col(df, column_map, role, fallbacks=None):
    """根据 column_map 查找实际的列名"""
    if column_map and role in column_map and column_map[role] in df.columns:
        return column_map[role]
    if fallbacks:
        for fb in fallbacks:
            if fb in df.columns:
                return fb
    return None


# ═══════════════════════════════════════════════════════════
# ⑧ 数据概览卡片
# ═══════════════════════════════════════════════════════════

def overview_cards_html(df=None, rfm_df=None, data_dir: str = None) -> str:
    """
    生成数据概览 HTML 卡片

    Returns:
        HTML 字符串，包含 5-6 个指标卡片
    """
    if df is None:
        _, rfm_df_load, _, _, _ = _load_data(data_dir)
        df_load, rfm_df_load, _, _, _ = _load_data(data_dir)
        df = df_load
        rfm_df = rfm_df_load if rfm_df is None else rfm_df

    if df is None or len(df) == 0:
        return """<div style="text-align:center;color:#9aa5b4;padding:40px;">
        暂无数据。请先在「数据导入」标签页上传 CSV 文件。
        </div>"""

    total_rows = len(df)
    valid_df = df[df["is_valid"]] if "is_valid" in df.columns else df
    total_sales = valid_df.get("total_amount", pd.Series([0])).sum()
    total_orders = df.get("order_id", pd.Series([0])).nunique() if "order_id" in df.columns else total_rows

    customer_count = len(rfm_df) if rfm_df is not None and len(rfm_df) > 0 else (
        df.get("customer_id", pd.Series([0])).nunique() if "customer_id" in df.columns else "—"
    )

    category_count = df.get("category", pd.Series([0])).nunique() if "category" in df.columns else "—"

    return_rate = 0
    if "returned" in valid_df.columns and len(valid_df) > 0:
        return_rate = valid_df["returned"].mean() * 100

    # 利润取不到就显示「—」，不要偷偷当成 0
    profit_total = valid_df["profit_margin"].sum() if profit_is_available(valid_df) else "—"
    profit_display = f"¥{profit_total:,.0f}" if isinstance(profit_total, (int, float)) else "—"

    cards = [
        ("📋 总订单", f"{total_orders:,}", "#1a73e8"),
        ("💰 总销售额", f"¥{total_sales:,.0f}", "#34a853"),
        ("👥 客户数", f"{customer_count:,}" if isinstance(customer_count, int) else str(customer_count), "#9334e6"),
        ("🏷️ 品类数", f"{category_count}" if isinstance(category_count, int) else str(category_count), "#fbbc04"),
        ("📦 退货率", f"{return_rate:.1f}%", "#ea4335" if return_rate > 10 else "#34a853"),
        ("📈 总利润", profit_display, "#0097a7"),
    ]

    html = '<div style="display:flex;flex-wrap:wrap;gap:12px;justify-content:center;">'
    for label, value, color in cards:
        html += f"""
        <div style="
            flex:1;min-width:140px;max-width:200px;
            background:#fff;border-radius:12px;padding:16px 20px;
            box-shadow:0 1px 4px rgba(0,0,0,0.08);border-left:4px solid {color};
            text-align:center;
        ">
            <div style="font-size:12px;color:#5a6475;margin-bottom:6px;">{label}</div>
            <div style="font-size:22px;font-weight:700;color:#1a1a2e;">{value}</div>
        </div>"""
    html += "</div>"
    return html


# ═══════════════════════════════════════════════════════════
# ① 销售额趋势折线图
# ═══════════════════════════════════════════════════════════

def sales_trend_chart(df=None, data_dir: str = None) -> go.Figure:
    """销售额趋势折线图（按月聚合 + 7日移动平均）"""
    needs_load = df is None
    if needs_load:
        df, _, column_map, _, _ = _load_data(data_dir)

    if df is None or len(df) == 0:
        fig = go.Figure()
        fig.add_annotation(text="暂无数据", x=0.5, y=0.5, showarrow=False, font=dict(size=16, color="#9aa5b4"))
        fig.update_layout(**COMMON_LAYOUT, title="销售额趋势")
        return fig

    # 找日期列和金额列
    date_col = None
    for c in ["_order_date_parsed", "order_date", "日期", "date"]:
        if c in df.columns:
            date_col = c
            break
    amount_col = "total_amount"

    if amount_col not in df.columns:
        fig = go.Figure()
        fig.add_annotation(text="未找到销售金额列", x=0.5, y=0.5, showarrow=False, font=dict(size=14, color="#ea4335"))
        fig.update_layout(**COMMON_LAYOUT, title="销售额趋势")
        return fig

    if date_col and date_col in df.columns:
        df_temp = df[[date_col, amount_col]].copy()
        df_temp[date_col] = pd.to_datetime(df_temp[date_col], errors="coerce")
        df_temp = df_temp.dropna(subset=[date_col])
        df_temp["month"] = df_temp[date_col].dt.to_period("M").dt.to_timestamp()
        monthly = df_temp.groupby("month")[amount_col].sum().reset_index()
        monthly.columns = ["日期", "销售额"]
        monthly = monthly.sort_values("日期")

        # 7 日移动平均（如果有日数据）
        daily = df_temp.groupby(df_temp[date_col].dt.date)[amount_col].sum().reset_index()
        daily.columns = ["日期", "销售额"]
        daily["日期"] = pd.to_datetime(daily["日期"])
        daily = daily.sort_values("日期")
        if len(daily) >= 7:
            daily["MA7"] = daily["销售额"].rolling(7, min_periods=1).mean()
    else:
        monthly = pd.DataFrame({"日期": [pd.Timestamp.now()], "销售额": [df[amount_col].sum()]})
        daily = None

    fig = go.Figure()

    # 月柱状图
    fig.add_trace(go.Bar(
        x=monthly["日期"],
        y=monthly["销售额"],
        name="月销售额",
        marker_color=COLORS["primary"],
        opacity=0.85,
        hovertemplate="%{x|%Y-%m}<br>销售额: ¥%{y:,.0f}<extra></extra>",
    ))

    # 七日移动平均线
    if daily is not None and len(daily) >= 7:
        fig.add_trace(go.Scatter(
            x=daily["日期"],
            y=daily["MA7"],
            name="7日移动平均",
            mode="lines",
            line=dict(color=COLORS["danger"], width=2),
            hovertemplate="%{x}<br>MA7: ¥%{y:,.0f}<extra></extra>",
        ))

    fig.update_layout(
        **COMMON_LAYOUT,
        title="📈 销售额趋势",
        xaxis_title="",
        yaxis_title="销售额 (元)",
        xaxis=dict(tickformat="%Y-%m", dtick="M1"),
    )

    return fig


# ═══════════════════════════════════════════════════════════
# ② 品类销售占比饼图
# ═══════════════════════════════════════════════════════════

def category_pie_chart(df=None, data_dir: str = None, top_n: int = 10) -> go.Figure:
    """品类销售占比饼图（Top N + 其他）"""
    if df is None:
        df, _, _, _, _ = _load_data(data_dir)

    if df is None or len(df) == 0:
        fig = go.Figure()
        fig.add_annotation(text="暂无数据", x=0.5, y=0.5, showarrow=False, font=dict(size=16, color="#9aa5b4"))
        fig.update_layout(**COMMON_LAYOUT, title="品类销售占比")
        return fig

    cat_col = "category"
    amount_col = "total_amount"

    if cat_col not in df.columns or amount_col not in df.columns:
        fig = go.Figure()
        msg = f"缺少必要列: {'品类' if cat_col not in df.columns else ''}{'金额' if amount_col not in df.columns else ''}"
        fig.add_annotation(text=msg.strip(), x=0.5, y=0.5, showarrow=False, font=dict(size=14, color="#ea4335"))
        fig.update_layout(**COMMON_LAYOUT, title="品类销售占比")
        return fig

    cat_sales = df.groupby(cat_col)[amount_col].sum().sort_values(ascending=False)
    top = cat_sales.head(top_n)

    if len(cat_sales) > top_n:
        other_sum = cat_sales.iloc[top_n:].sum()
        top = pd.concat([top, pd.Series({"其他": other_sum})])

    fig = go.Figure(data=[go.Pie(
        labels=top.index.tolist(),
        values=top.values.tolist(),
        hole=0.4,
        marker_colors=CATEGORY_COLORS[:len(top)],
        textinfo="label+percent",
        textfont=dict(size=11),
        hovertemplate="%{label}<br>销售额: ¥%{value:,.0f}<br>占比: %{percent}<extra></extra>",
    )])

    fig.update_layout(
        **COMMON_LAYOUT,
        title="🏷️ 品类销售占比",
        showlegend=False,
    )

    return fig


# ═══════════════════════════════════════════════════════════
# ③ 地区销售柱状图
# ═══════════════════════════════════════════════════════════

def region_bar_chart(df=None, data_dir: str = None) -> go.Figure:
    """地区销售金额 + 订单数双轴柱状图"""
    if df is None:
        df, _, _, _, _ = _load_data(data_dir)

    if df is None or len(df) == 0:
        fig = go.Figure()
        fig.add_annotation(text="暂无数据", x=0.5, y=0.5, showarrow=False, font=dict(size=16, color="#9aa5b4"))
        fig.update_layout(**COMMON_LAYOUT, title="地区销售分析")
        return fig

    region_col = "region"
    amount_col = "total_amount"

    if region_col not in df.columns:
        fig = go.Figure()
        fig.add_annotation(text="未找到地区列", x=0.5, y=0.5, showarrow=False, font=dict(size=14, color="#ea4335"))
        fig.update_layout(**COMMON_LAYOUT, title="地区销售分析")
        return fig

    region_stats = df.groupby(region_col).agg(
        销售额=(amount_col, "sum"),
        订单数=(amount_col, "count"),
    ).sort_values("销售额", ascending=True)

    fig = go.Figure(data=[go.Bar(
        x=region_stats["销售额"].values,
        y=region_stats.index.tolist(),
        name="销售额",
        orientation="h",
        marker_color=COLORS["primary"],
        opacity=0.85,
        hovertemplate="%{{y}}<br>销售额: ¥%{{x:,.0f}}<br>订单数: %{{customdata}}<extra></extra>",
        customdata=region_stats["订单数"].values,
        text=[f"¥{v:,.0f} ({n}单)" for v, n in zip(region_stats["销售额"].values, region_stats["订单数"].values)],
        textposition="outside",
        textfont=dict(size=10),
    )])

    fig.update_layout(
        **COMMON_LAYOUT,
        title="🗺️ 地区销售分析",
        xaxis_title="销售额 (元)",
        height=max(300, len(region_stats) * 30 + 80),
    )
    fig.update_xaxes(showgrid=True, gridcolor="#f0f2f6")
    fig.update_yaxes(showgrid=False)

    return fig


# ═══════════════════════════════════════════════════════════
# ④ RFM 客户分群 3D 散点图
# ═══════════════════════════════════════════════════════════

def rfm_scatter_3d(rfm_df=None, data_dir: str = None) -> go.Figure:
    """RFM 客户分群 3D 散点图"""
    if rfm_df is None:
        _, rfm_df, _, _, _ = _load_data(data_dir)

    if rfm_df is None or len(rfm_df) == 0:
        fig = go.Figure()
        fig.add_annotation(text="暂无 RFM 分群数据", x=0.5, y=0.5, showarrow=False,
                           font=dict(size=16, color="#9aa5b4"))
        fig.update_layout(**COMMON_LAYOUT, title="RFM 客户分群")
        return fig

    required = ["Recency", "Frequency", "Monetary"]
    if not all(c in rfm_df.columns for c in required):
        fig = go.Figure()
        fig.add_annotation(text="RFM 数据缺少必要列", x=0.5, y=0.5, showarrow=False,
                           font=dict(size=14, color="#ea4335"))
        fig.update_layout(**COMMON_LAYOUT, title="RFM 客户分群")
        return fig

    has_segment = "Segment" in rfm_df.columns

    if has_segment:
        segments = rfm_df["Segment"].unique()
        fig = go.Figure()
        for seg in segments:
            seg_data = rfm_df[rfm_df["Segment"] == seg]
            color = RFM_COLORS.get(seg, "#546e7a")
            fig.add_trace(go.Scatter3d(
                x=seg_data["Recency"],
                y=seg_data["Frequency"],
                z=seg_data["Monetary"],
                mode="markers",
                name=str(seg),
                marker=dict(
                    size=4,
                    color=color,
                    opacity=0.7,
                ),
                hovertemplate=f"<b>{seg}</b><br>R: {{%{{x:.0f}}天<br>F: %{{y:.0f}}次<br>M: ¥%{{z:,.0f}}<extra></extra>",
            ))
    else:
        fig = go.Figure(data=[go.Scatter3d(
            x=rfm_df["Recency"],
            y=rfm_df["Frequency"],
            z=rfm_df["Monetary"],
            mode="markers",
            marker=dict(size=3, color=COLORS["primary"], opacity=0.6),
            hovertemplate="R: %{{x:.0f}}天<br>F: %{{y:.0f}}次<br>M: ¥%{{z:,.0f}}<extra></extra>",
        )])

    fig.update_layout(
        **COMMON_LAYOUT,
        title="👥 RFM 客户分群 (3D)",
        scene=dict(
            xaxis_title="Recency (天)",
            yaxis_title="Frequency (次)",
            zaxis_title="Monetary (元)",
            camera=dict(eye=dict(x=1.8, y=1.8, z=1.2)),
        ),
        height=500,
    )

    return fig


# ═══════════════════════════════════════════════════════════
# ⑤ 退货率分组柱状图
# ═══════════════════════════════════════════════════════════

def return_rate_chart(df=None, data_dir: str = None, db_path: str = None) -> go.Figure:
    """各品类退货率 + 订单数分组图"""
    if df is None:
        df, _, _, _, _ = _load_data(data_dir)

    if df is None or len(df) == 0:
        fig = go.Figure()
        fig.add_annotation(text="暂无数据", x=0.5, y=0.5, showarrow=False, font=dict(size=16, color="#9aa5b4"))
        fig.update_layout(**COMMON_LAYOUT, title="退货率分析")
        return fig

    cat_col = "category"
    return_col = "returned"

    if return_col not in df.columns:
        fig = go.Figure()
        fig.add_annotation(text="数据中无退货标识列，无法分析退货率", x=0.5, y=0.5,
                           showarrow=False, font=dict(size=14, color="#ea4335"))
        fig.update_layout(**COMMON_LAYOUT, title="退货率分析")
        return fig

    plot_df = df[df["is_valid"]] if "is_valid" in df.columns else df

    governed_rows = []
    if "is_valid" in df.columns:
        try:
            from app.core.governed_data import governed_category_return_rates
            governed_rows = governed_category_return_rates(db_path=db_path)
        except Exception:
            governed_rows = []

    if governed_rows:
        cat_return = pd.DataFrame([
            {"category": r["category"], "退货率": float(r["return_rate"]), "订单数": int(r["orders"])}
            for r in governed_rows
        ])
        cat_col = "category"
    elif cat_col in plot_df.columns:
        cat_return = plot_df.groupby(cat_col).agg(
            退货率=(return_col, "mean"),
            订单数=(return_col, "count"),
        ).reset_index()
        cat_return["退货率"] = cat_return["退货率"] * 100
        cat_return = cat_return.sort_values("退货率", ascending=True)
    else:
        overall = plot_df[return_col].mean() * 100
        cat_return = pd.DataFrame({"category": ["全局"], "退货率": [overall], "订单数": [len(plot_df)]})
        cat_return = cat_return.rename(columns={"category": "category"})
        cat_col = "category"

    fig = go.Figure()

    colors = [COLORS["danger"] if r > 10 else COLORS["secondary"] for r in cat_return["退货率"]]

    cat_labels = cat_return[cat_col].tolist() if cat_col in cat_return.columns else cat_return.index.tolist()

    fig.add_trace(go.Bar(
        x=cat_return["退货率"].values,
        y=cat_labels,
        name="退货率",
        orientation="h",
        marker_color=colors,
        opacity=0.85,
        hovertemplate="%{{y}}<br>退货率: %{{x:.1f}}%<br>订单数: %{{customdata}}<extra></extra>",
        customdata=cat_return["订单数"].values,
        text=[f"{v:.1f}% ({n}单)" for v, n in zip(cat_return["退货率"].values, cat_return["订单数"].values)],
        textposition="outside",
        textfont=dict(size=10),
    ))

    fig.update_layout(
        **COMMON_LAYOUT,
        title="📦 退货率分析 (按品类)",
        xaxis_title="退货率 (%)",
        height=max(300, len(cat_return) * 35 + 80),
    )
    fig.update_xaxes(showgrid=True, gridcolor="#f0f2f6")

    return fig


# ═══════════════════════════════════════════════════════════
# ⑥ 特征重要性横向条形图
# ═══════════════════════════════════════════════════════════

def feature_importance_chart(data_dir: str = None, top_n: int = 15) -> go.Figure:
    """模型特征重要性横向条形图"""
    _, _, _, feature_names, sales_model = _load_data(data_dir)

    if sales_model is None:
        fig = go.Figure()
        fig.add_annotation(
            text="暂无模型数据。请先在「数据导入」标签页训练模型。",
            x=0.5, y=0.5, showarrow=False, font=dict(size=14, color="#9aa5b4"),
        )
        fig.update_layout(**COMMON_LAYOUT, title="特征重要性")
        return fig

    try:
        has_importance = hasattr(sales_model, "feature_importances_")
    except Exception as exc:  # noqa: BLE001
        print(f"  ⚠️ 检查特征重要性失败: {exc}")
        has_importance = False

    if not has_importance:
        fig = go.Figure()
        fig.add_annotation(
            text="暂无模型数据。请先在「数据导入」标签页训练模型。",
            x=0.5, y=0.5, showarrow=False, font=dict(size=14, color="#9aa5b4"),
        )
        fig.update_layout(**COMMON_LAYOUT, title="特征重要性")
        return fig

    try:
        importances = sales_model.feature_importances_
    except Exception as exc:  # noqa: BLE001
        print(f"  ⚠️ 读取特征重要性失败: {exc}")
        importances = None

    if importances is None:
        fig = go.Figure()
        fig.add_annotation(
            text="特征重要性暂不可用（模型对象不支持或读取失败）。",
            x=0.5, y=0.5, showarrow=False, font=dict(size=14, color="#9aa5b4"),
        )
        fig.update_layout(**COMMON_LAYOUT, title="特征重要性")
        return fig

    indices = np.argsort(importances)[::-1][:top_n]

    names = []
    for idx in indices:
        if feature_names and idx < len(feature_names):
            names.append(feature_names[idx])
        else:
            names.append(f"feature_{idx}")

    values = importances[indices]

    # 颜色渐变
    norm = (values - values.min()) / (values.max() - values.min() + 1e-8)
    colors_scale = [f"rgba(26,115,232,{0.3 + 0.7 * v:.2f})" for v in norm]

    fig = go.Figure(data=[go.Bar(
        x=values,
        y=names,
        orientation="h",
        marker_color=colors_scale,
        text=[f"{v:.4f}" for v in values],
        textposition="outside",
        textfont=dict(size=10),
        hovertemplate="<b>%{y}</b><br>重要度: %{x:.4f}<extra></extra>",
    )])

    fig.update_layout(
        **COMMON_LAYOUT,
        title="🔑 特征重要性 (Top {})".format(min(top_n, len(names))),
        xaxis_title="重要度",
        yaxis=dict(autorange="reversed"),
        height=max(300, len(names) * 28 + 80),
    )
    fig.update_xaxes(showgrid=True, gridcolor="#f0f2f6")

    return fig


# ═══════════════════════════════════════════════════════════
# ⑦ 利润分析柱状图
# ═══════════════════════════════════════════════════════════

def profit_chart(df=None, data_dir: str = None) -> go.Figure:
    """品类利润分析（利润总额 + 平均利润率）"""
    if df is None:
        df, _, _, _, _ = _load_data(data_dir)

    if df is None or len(df) == 0:
        fig = go.Figure()
        fig.add_annotation(text="暂无数据", x=0.5, y=0.5, showarrow=False, font=dict(size=16, color="#9aa5b4"))
        fig.update_layout(**COMMON_LAYOUT, title="利润分析")
        return fig

    cat_col = "category"
    profit_col = "profit_margin"
    amount_col = "total_amount"

    if profit_col not in df.columns or not profit_is_available(df):
        fig = go.Figure()
        fig.add_annotation(text="数据中无利润/成本列，利润指标不可用\n（已不再使用估算值代替）",
                           x=0.5, y=0.5, showarrow=False, font=dict(size=14, color="#fbbc04"))
        fig.update_layout(**COMMON_LAYOUT, title="利润分析")
        return fig

    if cat_col in df.columns and amount_col in df.columns:
        profit_stats = df.groupby(cat_col).agg(
            总利润=(profit_col, "sum"),
            总销售额=(amount_col, "sum"),
        ).reset_index()
        profit_stats["利润率"] = (profit_stats["总利润"] / profit_stats["总销售额"].replace(0, np.nan)) * 100
        profit_stats = profit_stats.sort_values("总利润", ascending=True)
    else:
        total_profit = df[profit_col].sum()
        total_sales = df[amount_col].sum() if amount_col in df.columns else 1
        profit_stats = pd.DataFrame({
            "category": ["全局"],
            "总利润": [total_profit],
            "利润率": [total_profit / total_sales * 100 if total_sales else 0],
        })
        cat_col = "category"

    fig = go.Figure()

    colors = [COLORS["secondary"] if p > 0 else COLORS["danger"]
              for p in profit_stats["总利润"]]

    cat_labels = profit_stats[cat_col].tolist()

    fig.add_trace(go.Bar(
        x=profit_stats["总利润"].values,
        y=cat_labels,
        name="总利润",
        orientation="h",
        marker_color=colors,
        opacity=0.85,
        hovertemplate="%{{y}}<br>利润: ¥%{{x:,.0f}}<br>利润率: %{{customdata:.1f}}%<extra></extra>",
        customdata=profit_stats["利润率"].values,
        text=[f"¥{v:,.0f} ({r:.1f}%)" for v, r in zip(profit_stats["总利润"].values, profit_stats["利润率"].values)],
        textposition="outside",
        textfont=dict(size=10),
    ))

    fig.update_layout(
        **COMMON_LAYOUT,
        title="💎 利润分析 (按品类)",
        xaxis_title="总利润 (元)",
        height=max(300, len(profit_stats) * 35 + 80),
    )

    return fig


# ═══════════════════════════════════════════════════════════
# 综合入口：生成所有图表
# ═══════════════════════════════════════════════════════════

def generate_all_charts(data_dir: str = None, db_path: str = None) -> dict:
    """
    生成所有可视化图表

    Args:
        data_dir: 数据目录路径
        db_path: 可选，显式指定业务数据库路径（多租户隔离）

    Returns:
        dict: {
            "overview_html": str,
            "sales_trend": plotly.Figure,
            "category_pie": plotly.Figure,
            "region_bar": plotly.Figure,
            "rfm_scatter": plotly.Figure,
            "return_rate": plotly.Figure,
            "feature_importance": plotly.Figure,
            "profit": plotly.Figure,
            "has_data": bool,
        }
    """
    df, rfm_df, _, _, _ = _load_data(data_dir, db_path=db_path)
    has_data = df is not None and len(df) > 0

    def _safe(fn, *args, **kwargs):
        """单张图失败不影响其余图表（例如沙箱/缺少浏览器时）。"""
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            print(f"  ⚠️ 图表生成失败 {getattr(fn, '__name__', fn)}: {exc}")
            return None

    results = {
        "overview_html": _safe(overview_cards_html, df=df, rfm_df=rfm_df) or "",
        "sales_trend": _safe(sales_trend_chart, df=df),
        "category_pie": _safe(category_pie_chart, df=df),
        "region_bar": _safe(region_bar_chart, df=df),
        "rfm_scatter": _safe(rfm_scatter_3d, rfm_df=rfm_df),
        "return_rate": _safe(return_rate_chart, df=df, db_path=db_path),
        "feature_importance": _safe(feature_importance_chart, data_dir=data_dir),
        "profit": _safe(profit_chart, df=df),
        "has_data": has_data,
    }
    return results


def export_chart_as_png(fig: go.Figure, filepath: str, width: int = 1200, height: int = 600, scale: float = 2.0):
    """
    将 Plotly 图表导出为 PNG 文件

    Args:
        fig: Plotly 图表
        filepath: 输出路径
        width: 宽度 (像素)
        height: 高度 (像素)
        scale: 缩放因子（提高清晰度）
    """
    fig.write_image(filepath, width=width, height=height, scale=scale)


def export_all_charts_as_png(data_dir: str = None, output_dir: str = None, db_path: str = None) -> dict:
    """
    将所有图表导出为 PNG 文件

    Args:
        data_dir: 数据目录
        output_dir: PNG 输出目录（默认托管在 storage/logs/ 下）
        db_path: 可选，显式指定业务数据库路径

    Returns:
        dict: {chart_name: png_filepath}
    """
    if output_dir is None:
        import tempfile
        from app import config
        os.makedirs(config.STORAGE_LOGS_DIR, exist_ok=True)
        output_dir = tempfile.mkdtemp(prefix="viz_charts_", dir=config.STORAGE_LOGS_DIR)

    os.makedirs(output_dir, exist_ok=True)

    charts = generate_all_charts(data_dir, db_path=db_path)
    png_paths = {}

    export_map = {
        "sales_trend": ("sales_trend.png", 1200, 500),
        "category_pie": ("category_pie.png", 800, 500),
        "region_bar": ("region_bar.png", 1000, 500),
        "rfm_scatter": ("rfm_scatter.png", 1000, 600),
        "return_rate": ("return_rate.png", 1000, 500),
        "feature_importance": ("feature_importance.png", 900, 500),
        "profit": ("profit.png", 1000, 500),
    }

    png_backend_ok = True  # 静态导出后端（kaleido + 无头浏览器）可用性
    for chart_key, (filename, w, h) in export_map.items():
        fig = charts.get(chart_key)
        if fig is not None:
            filepath = os.path.join(output_dir, filename)
            try:
                if not png_backend_ok:
                    raise RuntimeError("静态导出后端不可用，跳过")
                export_chart_as_png(fig, filepath, width=w, height=h)
                png_paths[chart_key] = filepath
            except Exception as e:
                if png_backend_ok:
                    png_backend_ok = False
                    print(f"  ⚠️ 导出 {chart_key} 失败: {e}")
                    print("     后续图表改用 HTML 备用图（PDF 中将不含图片，HTML 报告不受影响）")
                # 备用：导出交互式 HTML（浏览器里 iframe 内联渲染，无需 kaleido/Chrome）
                try:
                    html_path = os.path.join(output_dir, f"{chart_key}.html")
                    fig.write_html(html_path, include_plotlyjs=False, full_html=True)
                    print(f"     已生成 HTML 备用图: {html_path}")
                except Exception as e2:  # noqa: BLE001
                    print(f"     HTML 备用图也失败: {e2}")

    return png_paths


if __name__ == "__main__":
    # 测试：生成所有图表
    charts = generate_all_charts()
    print(f"数据可用: {charts['has_data']}")
    for name, fig in charts.items():
        if name != "overview_html" and name != "has_data" and fig is not None:
            print(f"  {name}: OK ({type(fig).__name__})")
    if charts["has_data"]:
        print("\n导出 PNG 测试...")
        pngs = export_all_charts_as_png()
        for name, path in pngs.items():
            print(f"  {name}: {path}")

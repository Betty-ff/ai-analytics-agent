# -*- coding: utf-8 -*-
"""
自动报告生成模块 — 支持 PDF / Markdown / HTML 三种格式
PDF 优先，使用 fpdf2 库，嵌入 Plotly 图表 PNG 和 LLM 叙事文本

流程：
  1. 采集分析数据 (DataModule)
  2. 生成可视化图表 PNG
  3. 调用 LLM 生成叙事文本
  4. 按模板组装完整报告
  5. 导出为 PDF / MD / HTML
"""
import os
import sys
import io
import json
import base64
import html as html_lib
import warnings
from datetime import datetime
from typing import Optional

import numpy as np
import pandas as pd
from analytics.auto_pipeline import profit_is_available, normalize_return_series

warnings.filterwarnings("ignore")

# path hack
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from analytics.visualization_module import (
    generate_all_charts,
    export_all_charts_as_png,
    overview_cards_html,
    _load_data,
)

# ═══════════════════════════════════════════════════════════
# 报告配置
# ═══════════════════════════════════════════════════════════

REPORT_SECTIONS = [
    {"key": "overview", "label": "数据概览", "default": True},
    {"key": "customer", "label": "客户分析 (RFM)", "default": True},
    {"key": "sales", "label": "销售分析", "default": True},
    {"key": "models", "label": "模型结果 (AutoML)", "default": True},
    {"key": "features", "label": "特征洞察", "default": True},
    {"key": "insights", "label": "综合业务建议", "default": True},
    {"key": "summary", "label": "总结与展望", "default": True},
]

# 中文字体路径（Windows + 常见位置）
CHINESE_FONT_PATHS = [
    "C:/Windows/Fonts/msyh.ttc",       # Microsoft YaHei
    "C:/Windows/Fonts/msyhbd.ttc",     # Microsoft YaHei Bold
    "C:/Windows/Fonts/simhei.ttf",      # SimHei
    "C:/Windows/Fonts/simsun.ttc",      # SimSun
    "C:/Windows/Fonts/simfang.ttf",     # SimFang (仿宋)
    "C:/Windows/Fonts/simkai.ttf",      # SimKai (楷体)
    "C:/Windows/Fonts/STSONG.TTF",     # 华文宋体
    "C:/Windows/Fonts/STKAITI.TTF",    # 华文楷体
]

CHINESE_FONT_CACHE = None  # 缓存找到的字体路径


def _find_chinese_font():
    """查找可用的中文字体，优先使用微软雅黑"""
    global CHINESE_FONT_CACHE
    if CHINESE_FONT_CACHE:
        return CHINESE_FONT_CACHE
    for path in CHINESE_FONT_PATHS:
        if os.path.exists(path):
            CHINESE_FONT_CACHE = path
            return path
    return None


def _find_serif_font():
    """查找衬线中文字体（仿宋/楷体，用于正式报告封面）"""
    serif_paths = [
        "C:/Windows/Fonts/simfang.ttf",
        "C:/Windows/Fonts/simkai.ttf",
        "C:/Windows/Fonts/STKAITI.TTF",
    ]
    for path in serif_paths:
        if os.path.exists(path):
            return path
    return _find_chinese_font()  # 降级


# ═══════════════════════════════════════════════════════════
# 数据采集
# ═══════════════════════════════════════════════════════════

class ReportDataCollector:
    """采集报告所需的全部分析数据"""

    def __init__(self, data_dir: str = None):
        if data_dir is None:
            base = os.path.dirname(os.path.abspath(__file__))
            data_dir = os.path.join(base, "dynamic_data")
        self.data_dir = data_dir
        self.df = None
        self.rfm_df = None
        self.column_map = {}
        self.model_info = {}

        self._load()

    def _load(self):
        df, rfm_df, column_map, feature_names, sales_model = _load_data(self.data_dir)
        self.df = df
        self.rfm_df = rfm_df
        self.column_map = column_map

        # 模型信息
        sales_path = os.path.join(self.data_dir, "sales_predictor.pkl")
        return_path = os.path.join(self.data_dir, "return_predictor.pkl")
        import joblib

        if os.path.exists(sales_path):
            try:
                model = joblib.load(sales_path)
                self.model_info["sales_model_type"] = str(model.best_estimator).split("(")[0] if hasattr(model, "best_estimator") else "LightGBM"
                if hasattr(model, "feature_importances_"):
                    imps = model.feature_importances_
                    top_idx = np.argsort(imps)[::-1][:5]
                    self.model_info["top_features"] = [
                        (feature_names[i] if feature_names and i < len(feature_names) else f"f{i}", float(imps[i]))
                        for i in top_idx
                    ]
            except Exception:
                pass

        if os.path.exists(return_path):
            try:
                model = joblib.load(return_path)
                self.model_info["return_model_type"] = str(model.best_estimator).split("(")[0] if hasattr(model, "best_estimator") else "XGBoost"
            except Exception:
                pass

    @property
    def has_data(self) -> bool:
        return self.df is not None and len(self.df) > 0

    def get_summary(self) -> dict:
        """获取详细数据摘要，供 LLM 叙事生成使用 — 包含深度分析所需的全部统计"""
        if not self.has_data:
            return {"error": "无数据"}

        df = self.df
        valid_df = df[df["is_valid"]] if "is_valid" in df.columns else df
        analysis_df = valid_df if len(valid_df) > 0 else df
        summary = {
            "total_rows": len(df),
            "valid_rows": len(valid_df),
            "valid_orders": int(analysis_df["order_id"].nunique()) if "order_id" in analysis_df.columns else len(analysis_df),
            "total_columns": len(df.columns),
            "columns": df.columns.tolist(),
        }

        # ── 时间维度 ──
        date_col = None
        for col in ["_order_date_parsed", "order_date"]:
            if col in df.columns:
                date_col = col
                break
        if date_col:
            dates = pd.to_datetime(df[date_col], errors="coerce")
            summary["date_range"] = f"{dates.min().strftime('%Y-%m-%d') if pd.notna(dates.min()) else 'N/A'} ~ {dates.max().strftime('%Y-%m-%d') if pd.notna(dates.max()) else 'N/A'}"
            # 月份数
            months = dates.dt.to_period("M").nunique()
            summary["months_covered"] = int(months)

        # ── 核心经营指标 ──
        if "total_amount" in analysis_df.columns:
            amt = analysis_df["total_amount"]
            summary["total_sales"] = float(amt.sum())
            summary["avg_sales"] = float(amt.mean())
            summary["median_sales"] = float(amt.median())
            summary["max_sales"] = float(amt.max())
            summary["min_sales"] = float(amt.min())
            summary["sales_std"] = float(amt.std())
            # 月度趋势（如果有日期列）
            if date_col:
                df_temp = analysis_df.copy()
                df_temp["_month"] = pd.to_datetime(analysis_df[date_col], errors="coerce").dt.to_period("M")
                monthly = df_temp.groupby("_month")["total_amount"].agg(["sum", "count"]).sort_index()
                summary["monthly_trend"] = {
                    str(k): {"sales": float(v["sum"]), "orders": int(v["count"])}
                    for k, v in monthly.tail(6).iterrows()
                }

        # 利润取不到就不进汇总，让下游章节显示「不可用」而不是 0
        if profit_is_available(analysis_df):
            profit = pd.to_numeric(analysis_df["profit_margin"], errors="coerce")
            summary["total_profit"] = float(profit.sum())
            summary["avg_profit"] = float(profit.mean())
            summary["profit_margin_pct"] = float(profit.sum() / summary["total_sales"] * 100) if summary.get("total_sales") else 0

        # ── 品类深度分析 ──
        if "category" in analysis_df.columns:
            cat_group = analysis_df.groupby("category").agg(
                total_sales=("total_amount", "sum"),
                order_count=("total_amount", "count"),
                avg_order_value=("total_amount", "mean"),
            ).sort_values("total_sales", ascending=False)

            if profit_is_available(analysis_df):
                profit = pd.to_numeric(analysis_df["profit_margin"], errors="coerce")
                cat_group["total_profit"] = profit.groupby(analysis_df["category"]).sum()
                cat_group["avg_profit"] = profit.groupby(analysis_df["category"]).mean()

            if "returned" in analysis_df.columns:
                # pandas 3 的字符串列 dtype 是 str，旧代码只认 object，
                # "Yes"/"No" 会原样参与 mean() 直接抛错，这里统一归一化成 0/1。
                ret_series = normalize_return_series(analysis_df["returned"])
                cat_group["return_rate"] = ret_series.groupby(analysis_df["category"]).mean() * 100

            summary["category_analysis"] = {
                str(cat): {
                    "total_sales": float(row["total_sales"]),
                    "order_count": int(row["order_count"]),
                    "avg_order_value": float(row["avg_order_value"]),
                    "sales_pct": float(row["total_sales"] / summary["total_sales"] * 100) if summary.get("total_sales") else 0,
                    "total_profit": float(row.get("total_profit", 0)),
                    "avg_profit": float(row.get("avg_profit", 0)),
                    "return_rate_pct": float(row.get("return_rate", 0)),
                }
                for cat, row in cat_group.iterrows()
            }
            summary["category_count"] = df["category"].nunique()
            # 帕累托分析
            cat_pcts = sorted([v["total_sales"] for v in summary["category_analysis"].values()], reverse=True)
            total = sum(cat_pcts)
            cumulative = 0
            for i, val in enumerate(cat_pcts):
                cumulative += val
                if cumulative / total >= 0.8:
                    summary["pareto_note"] = f"前 {i+1} 个品类贡献了 {cumulative/total*100:.1f}% 的销售额"
                    break

        # ── 区域深度分析 ──
        if "region" in analysis_df.columns:
            region_group = analysis_df.groupby("region").agg(
                total_sales=("total_amount", "sum"),
                order_count=("total_amount", "count"),
                avg_order_value=("total_amount", "mean"),
            ).sort_values("total_sales", ascending=False)
            summary["region_analysis"] = {
                str(reg): {
                    "total_sales": float(row["total_sales"]),
                    "order_count": int(row["order_count"]),
                    "avg_order_value": float(row["avg_order_value"]),
                    "sales_pct": float(row["total_sales"] / summary["total_sales"] * 100) if summary.get("total_sales") else 0,
                }
                for reg, row in region_group.iterrows()
            }

        # ── 退货深度分析 ──
        if "returned" in analysis_df.columns:
            ret_series = analysis_df["returned"]
            if ret_series.dtype == 'object':
                ret_series = ret_series.map({'Yes': 1, 'No': 0})
            summary["overall_return_rate_pct"] = float(ret_series.mean() * 100)
            summary["total_returns"] = int(ret_series.sum())
            summary["total_non_returns"] = int((1 - ret_series).sum())

            # 按品类退货率
            if "category" in analysis_df.columns:
                cat_returns = {}
                for cat in analysis_df["category"].unique():
                    cat_mask = analysis_df["category"] == cat
                    cat_ret = ret_series[cat_mask]
                    if len(cat_ret) > 0:
                        cat_returns[str(cat)] = float(cat_ret.mean() * 100)
                # 按退货率排序
                summary["category_return_rates"] = dict(sorted(cat_returns.items(), key=lambda x: x[1], reverse=True))
                # 最高和最低
                sorted_cats = sorted(cat_returns.items(), key=lambda x: x[1], reverse=True)
                if sorted_cats:
                    summary["highest_return_category"] = {"name": sorted_cats[0][0], "rate": sorted_cats[0][1]}
                    summary["lowest_return_category"] = {"name": sorted_cats[-1][0], "rate": sorted_cats[-1][1]}

        # 内置数据：用指标注册表的品类退货率覆盖 CSV returned（CSV 的退货标识与
        # returns 表不是同一份口径，直接用会让报告和问数/看板打架）。
        if "is_valid" in df.columns:
            try:
                from core.governed_data import governed_category_return_rates
                governed_rates = governed_category_return_rates()
            except Exception:
                governed_rates = []
            if governed_rates:
                summary["category_return_rates"] = {
                    str(r["category"]): float(r["return_rate"]) for r in governed_rates
                }
                for cat, item in summary.get("category_analysis", {}).items():
                    if cat in summary["category_return_rates"]:
                        item["return_rate_pct"] = summary["category_return_rates"][cat]
                ordered = sorted(governed_rates, key=lambda r: r["return_rate"], reverse=True)
                summary["highest_return_category"] = {
                    "name": ordered[0]["category"], "rate": float(ordered[0]["return_rate"])
                }
                summary["lowest_return_category"] = {
                    "name": ordered[-1]["category"], "rate": float(ordered[-1]["return_rate"])
                }

        # ── RFM 客户深度分析 ──
        if self.rfm_df is not None and len(self.rfm_df) > 0 and "Segment" in self.rfm_df.columns:
            rfm = self.rfm_df
            seg_counts = rfm["Segment"].value_counts()
            total_cust = len(rfm)
            summary["rfm_total_customers"] = total_cust
            summary["rfm_segment_count"] = rfm["Segment"].nunique()
            summary["rfm_segments"] = seg_counts.to_dict()  # {segment_name: count}

            seg_details = {}
            for seg in seg_counts.index:
                seg_mask = rfm["Segment"] == seg
                seg_data = rfm[seg_mask]
                detail = {
                    "count": int(seg_counts[seg]),
                    "pct": float(seg_counts[seg] / total_cust * 100),
                }
                # 各段 R/F/M 均值
                for metric in ["Recency", "Frequency", "Monetary"]:
                    if metric in seg_data.columns:
                        detail[f"avg_{metric}"] = float(seg_data[metric].mean())
                seg_details[str(seg)] = detail
            summary["rfm_segment_details"] = seg_details

        # ── 模型信息 ──
        summary["model_info"] = self.model_info

        # ── 预计算洞察 ──
        summary["computed_insights"] = self._compute_insights(summary)

        return summary

    def _compute_insights(self, summary: dict) -> list:
        """基于数据自动计算关键洞察，供 LLM 引用"""
        insights = []

        # 退货率评估
        ret_rate = summary.get("overall_return_rate_pct", 0)
        if ret_rate > 7:
            insights.append(f"退货率处于警戒水平（{ret_rate:.1f}%），需立即排查高退货率品类")
        elif ret_rate > 3:
            insights.append(f"退货率处于关注水平（{ret_rate:.1f}%），建议按品类下钻分析")
        else:
            insights.append(f"整体退货率健康（{ret_rate:.1f}%），处于行业优秀水平（行业平均 5-8%）")

        # 品类集中度
        cat_analysis = summary.get("category_analysis", {})
        if cat_analysis:
            top_cat = list(cat_analysis.keys())[0] if cat_analysis else None
            top_pct = list(cat_analysis.values())[0].get("sales_pct", 0) if cat_analysis else 0
            if top_pct > 40:
                insights.append(f"品类集中度偏高：{top_cat} 占比 {top_pct:.1f}%，过度依赖单一品类存在经营风险")
            elif top_pct > 20:
                insights.append(f"品类结构合理：头部品类 {top_cat} 占比 {top_pct:.1f}%，同时保持品类多样性")

        # 利润评估
        profit_pct = summary.get("profit_margin_pct")
        if profit_pct is None:
            insights.append("利润指标不可用：数据中既无利润列也无成本列，系统未做估算。补充成本数据后可重新评估盈利能力")
        elif profit_pct > 0:
            insights.append(f"整体利润率 {profit_pct:.1f}%，{'处于健康水平' if profit_pct > 15 else '仍有优化空间，建议关注高利润品类扩张'}")

        # RFM 高价值占比
        seg_details = summary.get("rfm_segment_details", {})
        high_value = seg_details.get("高价值客户", {})
        if high_value:
            hv_pct = high_value.get("pct", 0)
            if hv_pct < 10:
                insights.append(f"高价值客户占比偏低（{hv_pct:.1f}%），客户资产运营存在较大提升空间")
            else:
                insights.append(f"高价值客户占比 {hv_pct:.1f}%，贡献核心收入，应重点维护")

        return insights


# ═══════════════════════════════════════════════════════════
# LLM 叙事生成
# ═══════════════════════════════════════════════════════════

def generate_narrative(data_summary: dict, section: str = "all") -> str:
    """
    使用 Ollama LLM 生成报告叙事文本

    Args:
        data_summary: ReportDataCollector.get_summary() 返回的数据摘要
        section: 指定章节 ("all" / "overview" / "customer" / "sales" / "insights")

    Returns:
        叙事文本 (Markdown 格式)
    """
    import ollama
    from config import OLLAMA_BASE_URL, LLM_MODEL

    # 将摘要转为简洁的 JSON 字符串（去除预计算洞察以节省空间，它们已融入 prompt）
    summary_compact = {k: v for k, v in data_summary.items() if k != "computed_insights"}
    summary_str = json.dumps(summary_compact, ensure_ascii=False, indent=2)
    if len(summary_str) > 6000:
        summary_str = summary_str[:6000] + "\n... (截断)"

    section_prompts = {
        "overview": """你是一名资深电商数据分析师，正在为管理层撰写一份专业的电商数据分析报告。请根据以下数据摘要，撰写"数据概览"章节（400-600字）：

### 内容要求
1. **数据规模与范围**：描述数据集的时间跨度、记录数、覆盖的维度（品类数、地区数等），并解释这些数据的业务含义
2. **核心经营指标**：总销售额、平均客单价、总利润等关键财务指标，并与行业一般水平做对比判断
3. **数据质量评估**：对数据完整性、一致性做简要评估，说明是否适合深度分析
4. **分析框架说明**：简要说明本报告采用的分析方法（RFM 客户分群、机器学习预测建模、多维度交叉分析等）

### 输出格式
- 使用 Markdown 格式，## 一、数据概览 作为标题
- 关键数字用 **加粗** 突出
- 使用分项列表组织信息
- 中文输出，专业但不晦涩，让非技术管理者也能理解""",

        "customer": """你是一名资深电商数据分析师，专精于客户运营与用户增长。请根据以下 RFM 客户分群数据，撰写"客户分析"章节（500-700字）：

### 内容要求
1. **RFM 分群画像**：详细描述每个客户群体（高价值/潜力/一般/流失风险）的规模、消费特征、行为模式。不仅要列出数字，更要解释每个群体背后的消费心理和行为逻辑
2. **高价值客户深度剖析**：这类客户的核心行为特征是什么？他们的购买频次、客单价、品类偏好有何规律？贡献了多少收入和利润？
3. **流失风险客户诊断**：识别流失风险客户的早期信号（如购买间隔延长、客单价下降、负面品类集中等），量化流失风险敞口
4. **客户生命周期策略矩阵**：针对不同客群，给出具体的运营策略：
   - 高价值客户 → 如何维系和 upsell
   - 潜力客户 → 如何提升客单价和频次
   - 一般客户 → 如何激活和培养
   - 流失风险客户 → 如何挽回
5. **可量化的目标**：每条策略给出可量化的目标（如"预计可提升复购率 X%"）

### 输出格式
- 使用 Markdown 格式，## 二、客户分析 作为标题
- 使用表格展示 RFM 分群统计
- 策略建议用编号列表，每条包含「对象→策略→预期效果」
- 中文输出，数据驱动，避免空洞的营销术语""",

        "sales": """你是一名资深电商数据分析师，专精于品类管理和供应链优化。请根据以下销售数据，撰写"销售分析"章节（500-700字）：

### 内容要求
1. **品类结构分析**：
   - 各品类销售额排名和占比（使用帕累托分析思路：哪些 20% 品类贡献了 80% 收入？）
   - 识别明星品类（高增长+高利润）、现金牛品类（稳定+高利润）、问题品类（低增长+低利润）
   - 分析品类之间的关联购买模式
2. **区域市场分析**：
   - 各区域销售贡献和增长潜力
   - 识别高渗透率区域和待开发区域
   - 区域间的客单价和品类偏好差异
3. **退货与风险分析**：
   - 整体退货率及行业对标
   - 按品类拆解退货率，识别高风险品类
   - 分析退货的可能原因（质量问题/描述不符/物流损坏等）
   - 量化退货造成的利润损失
4. **利润效率分析**：
   - 各品类的利润率排名
   - 识别"高销售额但低利润"的陷阱品类
   - 建议优化方向

### 输出格式
- 使用 Markdown 格式，## 三、销售分析 作为标题
- 使用表格展示品类/区域排名
- 中文输出，每个分析点都要有数据支撑""",

        "insights": """你是一名资深电商战略顾问，曾为多家头部电商平台提供咨询服务。请根据以上所有分析数据，撰写"综合业务建议"章节（600-800字）：

### 内容要求
基于数据洞察，给出 4-6 条**具体、可执行、有量化目标**的业务建议。每条建议必须包含：

1. **背景与问题**（1-2 句）：当前数据反映出的具体问题或机会
2. **建议措施**（2-3 句）：具体的执行方案，包括负责部门、执行周期、所需资源
3. **预期效果**（1-2 句）：量化预估（如"预计可提升销售额 X%"、"预计降低退货率 X 个百分点"）
4. **风险与注意事项**（1 句）：执行中可能遇到的障碍和应对思路

### 建议需覆盖以下维度（每条建议一个维度）：
- 💰 **收入增长**：如何通过品类优化、定价策略提升销售额
- 👥 **客户运营**：如何提升客户 LTV、降低 CAC
- 📦 **风险管控**：如何降低退货率、优化库存
- 📊 **数据能力**：如何建立持续监控体系，形成数据驱动决策闭环
- 🔄 **运营效率**：如何提升利润率、降低运营成本

### 输出格式
- 使用 Markdown 格式，## 四、综合业务建议 作为标题
- 每条建议使用 ### 标题（如 ### 建议一：xxxx）
- 每条建议内用编号列表展开
- 最后附一段总结语，强调最重要的 1-2 个优先事项
- 中文输出，避免空泛的管理咨询套话，每句话都要有数据锚点""",

        "all": """你是一名拥有 15 年经验的电商数据分析总监，曾为京东、天猫等头部平台提供战略咨询服务。你的分析报告以「数据密度高、逻辑链条完整、建议可落地」著称。

请根据以下数据摘要，撰写一份专业电商数据分析报告（2000-3000 字），使用 Markdown 格式。

═══ 写作风格规范 ═══

你必须遵循以下写作原则：
1. **因果穿透**：不只说「退货率 8.3%」，要说「退货率 8.3%，高于行业基准 5-8%，主要因为服装品类（12.1%）拉高整体均值，推测与尺码适配度和商品详情页信息完整度相关」
2. **行业对标**：每个指标尽可能给出行业参考范围，判断当前处于什么水平（优秀/良好/警戒/落后）
3. **数据互证**：不同章节的结论要相互印证。如客户分析发现「高价值客户集中在 South 区域」，销售分析应呼应「South 区域客单价和复购率均领先」
4. **量化一切**：禁止使用「显著」「较为」「一定的」「比较」等模糊词汇。用具体数字、百分比、倍数替代
5. **结构化表达**：关键对比信息用表格呈现，因果分析用段落文字展开

═══ 报告结构 ═══

## 一、数据概览

先写一段开场白（2-3 句），概括本报告的分析目的和数据基础。

然后插入核心经营指标表：

| 指标 | 数值 | 行业基准 | 水平评估 | 解读 |
|------|------|---------|---------|------|
| 总销售额 | ¥XXX 万 | — | — | 报告期合计，覆盖 XX 个月 |
| 总利润 | ¥XXX 万 | — | — | 整体利润率 XX% |
| 平均客单价 | ¥XXX | ¥80-150 | 中等/偏高 | 反映商品定位与用户消费力 |
| 总订单数 | XXX 单 | — | — | 月均约 XX 单 |
| 整体退货率 | XX% | 5-8% | 正常/警戒/偏高 | 退货主要集中在 XX 品类 |
| SKU/品类数 | XX 个/XX 类 | — | — | 品类覆盖广度 |
| 覆盖区域 | XX 个 | — | — | 区域分布均衡性评估 |

表后写一段分析（150-200 字）：
- 数据规模是否足以支撑可靠分析？
- 退货率与行业对比的初步判断
- 利润率水平反映了怎样的商业模式特征（薄利多销 vs 高附加值）？
- 本报告采用的方法论简介（RFM 客户分群、帕累托分析、利润效率矩阵、机器学习预测建模、AutoML 模型对比）

## 二、客户分析

先写一段引入文字（80-120 字）：
- 客户资产是电商的生命线。通过对 XX 名客户的 RFM 三维度分析，揭示了 XX 类差异化客群的消费行为模式。高价值客户以 X% 的人数贡献了 X% 的收入，呈现出典型的 Pareto 分布特征，说明客户价值集中度较高，精细化运营 ROI 可观。

然后插入 RFM 客群画像表：

| 客群名称 | 人数 | 占比 | 人均消费(¥) | 人均频次(次) | 平均最近购买(天) | 贡献收入占比 | 核心行为特征 |
|----------|------|------|------------|------------|----------------|------------|-------------|
| 高价值客户 | XX | XX% | ¥XXX | XX | XX | XX% | 高频高额、品类覆盖广、退货率低 |
| 潜力客户 | XX | XX% | ¥XXX | XX | XX | XX% | 客单高但频次低，需激活复购 |
| 一般客户 | XX | XX% | ¥XXX | XX | XX | XX% | 消费行为稳定但黏性不足 |
| 流失风险 | XX | XX% | ¥XXX | XX | XX | XX% | 购买间隔 >XX 天，仅购 XX 品类 |
| 流失客户 | XX | XX% | ¥XXX | XX | XX | XX% | 超过 XX 天未回购，濒临流失 |

表后写深度分析（200-300 字），逐群展开：
- **高价值客户**：这类客户的品类偏好是什么？平均生命周期价值（LTV）估计是多少？他们的复购周期规律是什么？是否存在季节性波动？这类客户的获客渠道和首次购买特征是什么？
- **潜力客户**：为什么客单价高但频次低？是品类限制还是触达不足？提升复购率的最佳切入点是什么？
- **流失风险客户**：距离上次购买超过多少天？最后购买的是哪个品类？是否有特定的流失触发事件（如某次退货后不再购买）？这类客户的挽回成本与新客获取成本的对比？
- 最后给出分群运营策略矩阵：

| 客群 | 运营目标 | 核心策略 | 触达渠道 | KPI | 预期提升 |
|------|---------|---------|---------|-----|---------|
| 高价值客户 | 维系 + Upsell | VIP 权益、专属客服、新品优先 | 短信/App Push | 复购率 | +X% |
| 潜力客户 | 提频次 | 品类关联推荐、满减券 | 邮件/App | 月均购买频次 | +X次 |
| 一般客户 | 激活 | 签到积分、首单优惠升级 | 公众号/社群 | 月活率 | +X% |
| 流失风险 | 挽回 | 大额限时券、情感召回 | 短信+Push | 召回率 | +X% |

## 三、销售分析

先写品类分析引入（60-80 字），然后插入品类结构表：

| 品类 | 销售额(¥万) | 占比 | 利润率 | 退货率 | 月均销量 | 同比趋势 | BCG定位 |
|------|-----------|------|--------|--------|---------|---------|---------|
| ... | ¥XX | XX% | XX% | XX% | XX单 | +XX% | 明星 |
| ... | ¥XX | XX% | XX% | XX% | XX单 | +XX% | 现金牛 |
| ... | ¥XX | XX% | XX% | XX% | XX单 | -XX% | 问题 |
| ... | ¥XX | XX% | XX% | XX% | XX单 | -XX% | 瘦狗 |

表后帕累托分析（100-150 字）：
- 明确指出「前 X 个品类（占比 XX%）贡献了 XX% 的销售额」，是否符合经典 20/80 法则？
- 明星品类（高增长+高利润）有哪些？它们的共同特征是什么（如高客单、低退货、特定区域偏好）？
- 问题品类（低增长+低利润）的症结在哪里？是市场饱和、竞争加剧还是产品力不足？
- 是否存在「高销低利」的陷阱品类——销售额排名靠前但利润率显著低于均值？这类品类是否在补贴获客？

再插入区域市场表：

| 区域 | 销售额(¥万) | 占比 | 客单价(¥) | 退货率 | 高价值客户占比 | 渗透率 |
|------|-----------|------|----------|--------|-------------|--------|
| ... | ¥XX | XX% | ¥XXX | XX% | XX% | ★★★ |
| ... | ¥XX | XX% | ¥XXX | XX% | XX% | ★★☆ |
| ... | ¥XX | XX% | ¥XXX | XX% | XX% | ★☆☆ |

表后区域分析（100-150 字）：
- 区域间客单价差异的驱动因素（品类偏好不同？消费力差异？物流覆盖差异？）
- 低渗透率区域是「待开发市场」还是「天然低需求」？判断依据是什么？
- 退货率的区域差异是否与物流时效、包装质量有关？

退货分析（80-120 字）：
- 按品类拆解退货率，识别高于均值 1.5 倍以上的高风险品类
- 估算退货造成的利润损失（退货率 × 平均利润率 × 销售额）
- 区分「可避免退货」（尺码不符、描述不准）和「不可抗力退货」（物流损坏）

## 四、综合业务建议

写一段引言（50-80 字）：
- 基于以上全维度分析，提炼出以下 X 条有明确量化目标和 ROI 预估的可执行建议，涵盖收入增长、客户运营、风险管控、数据能力和运营效率五大维度。

给出 4-5 条建议，每条用以下格式：

### 建议一：[精炼标题，如「优化服装品类尺码推荐，目标降低退货率 2 个百分点」]

| 维度 | 内容 |
|------|------|
| **问题诊断** | 基于数据的具体问题陈述，包含量化证据。（如：Fashion 品类退货率 12.1%，是全平台均值的 2.3 倍。该品类 6,254 单中约 757 单退货，按平均利润率 15% 估算，年化利润损失约 ¥XX 万） |
| **建议措施** | 具体执行方案（如：①上线尺码推荐 AI 助手，用户输入身高体重后自动匹配尺码；②在商品详情页增加买家实拍图和尺码评价标签；③对退货率 >10% 的 SKU 触发自动预警并下架优化）。负责部门：商品运营部 + 技术部。实施周期：4-6 周 |
| **预期效果** | 保守估计退货率可从 12.1% 降至 10%（降幅 2.1pp），年化减少退货 XX 单，挽回利润约 ¥XX 万。投入产出比约 1:X |
| **风险与应对** | 尺码推荐模型初期准确率可能不足，建议先用规则引擎（身高-尺码对照表）作为冷启动方案，同时收集反馈数据持续迭代 |

建议必须覆盖以下维度：
- 💰 收入增长（至少 1 条）
- 👥 客户运营（至少 1 条）
- 📦 风险管控（至少 1 条）
- 📊 数据能力或运营效率（至少 1 条）

## 五、总结与展望

写一段总结（100-150 字），提炼本次分析最核心的 3 个发现，每个发现 2-3 句话，包含数据论据和业务含义。

然后给出下阶段重点方向（2-3 个），每个方向 1-2 句话说明价值和预期收益。

最后插入优先级矩阵：

| 优先级 | 行动项 | 预期核心收益 | 实施难度 | 建议时间线 | 负责部门 |
|--------|--------|------------|---------|-----------|---------|
| P0 | ... | 量化收益描述 | 低 | 1 个月内 | XX部 |
| P1 | ... | 量化收益描述 | 中 | 1-3 个月 | XX部 |
| P2 | ... | 量化收益描述 | 高 | 3-6 个月 | XX部 |

═══ 关键要求 ═══
- 每个观点必须有具体数字支撑，引用摘要中的数据
- 关键数字用 **加粗**
- 表格必须填充实际数据（不能留 XXX 占位符），至少 6 个表格
- 每个章节表格前后的分析段落同等重要——表格呈现数据，文字解读因果
- 中文输出，专业但不晦涩
- 跨章节结论要逻辑自洽，前后呼应
- 所有百分比和金额计算必须基于摘要中的原始数据，不得凭空编造""",
    }

    prompt_template = section_prompts.get(section, section_prompts["all"])
    insights_text = ""
    if data_summary.get("computed_insights"):
        insights_text = "\n".join(f"• {ins}" for ins in data_summary["computed_insights"])
    full_prompt = f"""{prompt_template}

---

**预计算数据洞察（请在你的分析中引用）：**
{insights_text}

**详细数据摘要：**
```json
{summary_str}
```

请直接输出内容，不要输出 JSON 或解释性文字。"""

    # 按当前 LLM provider 走：外部 OpenAI 兼容接口（DeepSeek 等）或本地 Ollama。
    # 之前这里写死 ollama.Client，LLM_PROVIDER=openai 时会把 "deepseek-flash"
    # 发给本地 Ollama，必然 404，然后整篇报告退化成模板。
    try:
        from sql_rag.ollama_model import create_ollama_model_callable
        call = create_ollama_model_callable(temperature=0.3, num_predict=6144)
        return call(full_prompt).strip()
    except Exception as e:
        print(f"⚠️ AI 叙事生成失败，改用本地模板：{e}")
        return _fallback_narrative(data_summary, section)


def _fallback_narrative(data_summary: dict, section: str = "all") -> str:
    """LLM 不可用时的备用叙事模板 — 基于数据深度填充"""
    parts = []
    total_rows = data_summary.get("total_rows", 0)
    valid_rows = data_summary.get("valid_rows", total_rows)
    total_sales = data_summary.get("total_sales", 0)
    avg_sales = data_summary.get("avg_sales", 0)
    date_range = data_summary.get("date_range", "—")
    cat_count = data_summary.get("category_count", "—")
    overall_return_rate = data_summary.get("overall_return_rate", 0)
    total_profit = data_summary.get("total_profit")  # 利润不可用时为 None
    profit_available = total_profit is not None
    profit_display = f"¥{total_profit:,.0f}" if profit_available else "—（缺少成本/利润列，未估算）"
    profit_pct_display = (f"{total_profit / total_sales * 100:.1f}%" if profit_available and total_sales > 0
                          else "—（缺少成本/利润列，未估算）")
    top_cats = data_summary.get("top_categories", {})
    top_regions = data_summary.get("top_regions", {})
    rfm = data_summary.get("rfm_segments", {})
    model_info = data_summary.get("model_info", {})

    if section in ("overview", "all"):
        pass
        parts.append(f"""## 一、数据概览

### 1.1 数据规模

本数据集共包含 **{total_rows:,}** 条交易记录（其中有效订单 **{valid_rows:,}** 笔，口径 completed/paid），时间跨度为 **{date_range}**，覆盖 **{cat_count}** 个品类。数据已通过 ETL 管道完成清洗、去重和特征工程处理，可用于深度分析。

### 1.2 核心经营指标

| 指标 | 数值 | 说明 |
|------|------|------|
| 总销售额 | ¥{total_sales:,.0f} | 有效订单成交额（已扣折扣） |
| 平均客单价 | ¥{avg_sales:,.2f} | 有效订单的平均交易金额 |
| 总利润 | {profit_display} | 有效订单毛利（已扣成本） |
| 整体利润率 | {profit_pct_display} | 毛利占有效订单销售额的比例 |
| 整体退货率 | {overall_return_rate:.1f}% | 退货订单占有效订单的比例 |

### 1.3 分析框架

本报告采用以下分析框架：
- **RFM 客户分群模型**：基于最近购买时间（Recency）、购买频率（Frequency）、消费金额（Monetary）三个维度对客户进行分层
- **机器学习预测模型**：使用 {model_info.get('sales_model_type', 'LightGBM')} 进行销售额预测，{model_info.get('return_model_type', 'XGBoost')} 进行退货预测
- **多维度交叉分析**：从品类、区域、时间、客户四个维度进行下钻分析

### 1.4 数据质量评估

数据经自动预处理管道检测：缺失值已通过中位数/众数填充处理，异常值已通过 IQR 方法识别并标记，数据完整性和一致性满足分析要求。
""")

    if section in ("customer", "all"):
        parts.append("## 二、客户分析\n")
        if rfm:
            total_cust = sum(rfm.values())
            parts.append(f"### 2.1 RFM 客户分群概览\n")
            parts.append(f"基于 RFM 模型（Recency / Frequency / Monetary），将 **{total_cust}** 位客户划分为 **{len(rfm)}** 个群体：\n")
            parts.append("| 客户群体 | 人数 | 占比 | 特征描述 | 运营策略 |")
            parts.append("|----------|------|------|----------|----------|")

            segment_insights = {
                "高价值客户": ("购买频次高、客单价高、最近活跃", "VIP 专属权益、个性化推荐、early access 新品体验"),
                "潜力客户": ("消费能力较强但购买频次偏低", "定向满减券、品类搭配推荐、会员升级引导"),
                "一般客户": ("消费频次和金额处于中位水平", "签到有礼、限时折扣激活、社交裂变引导"),
                "流失风险客户": ("最近未购买、购买间隔拉长", "大额挽回券、个性化 win-back 邮件、客服回访"),
            }

            for seg, count in sorted(rfm.items(), key=lambda x: x[1], reverse=True):
                pct = count / total_cust * 100 if total_cust > 0 else 0
                insight = segment_insights.get(seg, ("需进一步分析", "持续观察"))
                parts.append(f"| **{seg}** | {count} 人 | {pct:.1f}% | {insight[0]} | {insight[1]} |")

            # 高价值客户贡献度分析
            high_value = rfm.get("高价值客户", 0)
            high_value_pct = high_value / total_cust * 100 if total_cust > 0 else 0
            parts.append(f"""
### 2.2 高价值客户深度剖析

高价值客户共 **{high_value}** 人，占总客户数的 **{high_value_pct:.1f}%**。根据 RFM 模型的特征，这类客户具备以下行为模式：
- **最近购买时间（R）**：通常在 30 天内有过购买行为
- **购买频率（F）**：购买频次显著高于平均水平
- **消费金额（M）**：客单价和累计消费均处于 top 20%

> ⚠️ **关键发现**：如果高价值客户占比不足 15%，说明客户资产运营存在较大提升空间，需要从潜力客户中加速孵化。

### 2.3 流失风险客户诊断

流失风险客户是指最近一次购买距今超过平均值 1.5 倍标准差的客户群体。这类客户的早期信号包括：
- 购买间隔持续延长
- 客单价出现下降趋势
- 浏览但不购买的频率增加
- 负面品类（高退货率品类）的购买比例上升

> 📊 **风险敞口量化**：假设流失风险客户的年消费额为平均客单价的 3 倍，则潜在收入损失约为 ¥{data_summary.get('avg_sales', 0) * rfm.get('流失风险客户', 0) * 3:,.0f}。

### 2.4 客户生命周期策略矩阵

1. **高价值客户 — 维系 + Upsell**：建立 VIP 分级体系，提供专属客服、生日礼遇、新品优先购等权益；基于购买历史推荐互补品类，目标将客单价提升 15-20%
2. **潜力客户 — 提频 + 提额**：通过品类搭配推荐和满减券引导多品类购买；设置消费里程碑奖励（如累计消费满 ¥X 解锁折扣），目标将月均购买频次提升 1 次
3. **一般客户 — 激活 + 培养**：通过签到打卡、限时秒杀等日常互动保持品牌触达；利用社交裂变（邀请有礼）拓展新客户，目标将活跃度提升 30%
4. **流失风险客户 — 预警 + 挽回**：建立流失预警模型，在客户进入沉默期第 30 天自动触发 win-back 流程；发送个性化大额券（ROI 测算后确定面额），目标挽回率 15-25%
""")
        else:
            parts.append("### 2.1 说明\n\n当前数据未包含客户维度的分群信息。建议在后续版本中引入客户 ID，以便进行 RFM 分析和客户生命周期管理。\n")

    if section in ("sales", "all"):
        parts.append("## 三、销售分析\n")

        # 动态子章节编号
        sales_sub = 0

        if top_cats:
            sales_sub += 1
            parts.append(f"### 3.{sales_sub} 品类结构分析\n")
            parts.append("| 排名 | 品类 | 销售额 | 占比 | 累计占比 |")
            parts.append("|------|------|--------|------|----------|")
            total_top_sales = sum(top_cats.values())
            cum_pct = 0
            for i, (cat, sales) in enumerate(list(top_cats.items()), 1):
                pct = sales / total_top_sales * 100 if total_top_sales > 0 else 0
                cum_pct += pct
                parts.append(f"| {i} | {cat} | ¥{sales:,.0f} | {pct:.1f}% | {cum_pct:.1f}% |")

            # 帕累托分析
            top2_count = min(2, len(top_cats))
            top2_pct = sum(list(top_cats.values())[:top2_count]) / total_top_sales * 100 if total_top_sales > 0 else 0
            parts.append(f"""
> 📊 **帕累托分析**：前 {top2_count} 个品类贡献了 **{top2_pct:.1f}%** 的销售额。{'已形成明显的头部集中效应，建议优先保证头部品类的供应链稳定性。' if top2_pct > 60 else '品类集中度适中，仍有长尾优化空间，建议分析低销量品类的利润贡献决定去留。'}
""")

        if top_regions:
            sales_sub += 1
            parts.append(f"### 3.{sales_sub} 区域市场分析\n")
            parts.append("| 排名 | 区域 | 销售额 |")
            parts.append("|------|------|--------|")
            total_region_sales = sum(top_regions.values())
            for i, (region, sales) in enumerate(list(top_regions.items()), 1):
                pct = sales / total_region_sales * 100 if total_region_sales > 0 else 0
                parts.append(f"| {i} | {region} | ¥{sales:,.0f} ({pct:.1f}%) |")

        sales_sub += 1
        parts.append(f"""
### 3.{sales_sub} 退货与风险分析

整体退货率为 **{overall_return_rate:.1f}%**。

| 退货率区间 | 评估 | 建议动作 |
|------------|------|----------|
| < 3% | ✅ 健康 | 维持现有品控标准 |
| 3% - 7% | ⚠️ 关注 | 分析退货原因，优化商品描述 |
| > 7% | 🔴 警戒 | 立即排查品控和物流环节 |

> {'当前整体退货率处于警戒水平，建议按品类下钻分析，定位高退货率品类并采取针对性措施。' if overall_return_rate >= 3 else '当前整体退货率处于健康水平，但仍需按品类拆解监控，防止局部风险。'}
""")

        sales_sub += 1
        profit_line_1 = (f"总利润为 **¥{total_profit:,.0f}**，整体利润率为 "
                         f"**{total_profit / total_sales * 100:.1f}%**（总利润/总销售额）。"
                         if profit_available and total_sales > 0
                         else "总利润与利润率 **—（缺少成本/利润列，未估算）**，本报告不做利润口径的业务结论。")
        parts.append(f"""
### 3.{sales_sub} 利润效率分析

{profit_line_1}

> 💡 **优化方向**：识别"高销售额但低利润率"的品类，评估其战略价值（引流品 vs 利润品），对低价值品类考虑缩减资源投入或提价优化。
""")

    if section in ("insights", "all"):
        parts.append("## 四、综合业务建议\n")

        # 基于实际数据生成针对性建议
        profit_pct = (total_profit / total_sales * 100
                      if profit_available and total_sales > 0 else None)
        high_value_pct = (rfm.get("高价值客户", 0) / sum(rfm.values()) * 100) if rfm and sum(rfm.values()) > 0 else 0

        rec_id = 1
        profit_bg = (f"当前整体利润率为 {profit_pct:.1f}%，存在优化空间。部分品类可能是\"高销售额低利润\"的陷阱品类。"
                     if profit_pct is not None
                     else "当前数据没有可用的成本/利润字段，无法计算利润率；建议先补全成本列，再按本建议分析。")
        profit_effect = ("**预期效果**：整体利润率有望提升 2-5 个百分点\n" if profit_pct is not None else "")
        parts.append(f"""### 建议{rec_id}：优化品类组合，提升整体利润率

**背景**：{profit_bg}

**建议措施**：
- 按品类计算 ROI（利润率 × 销售额占比），对低 ROI 品类做深入分析
- 对利润率低于平均水平 50% 的品类，评估是否可以通过提价、优化供应链或缩减资源投入来改善
- 将营销资源向高利润品类倾斜，目标将高利润品类销售额占比提升 10%

{profit_effect}
**风险提示**：注意区分引流品和利润品，引流品即使利润低也不能简单砍掉，需评估其带动关联销售的能力
""")
        rec_id += 1

        parts.append(f"""### 建议{rec_id}：建立客户分层运营体系，提升 LTV

**背景**：当前高价值客户占比为 {high_value_pct:.1f}%，{'低于健康水平（建议 ≥15%）' if high_value_pct < 15 else '处于合理水平，可进一步扩大'}。

**建议措施**：
- 为高价值客户建立专属服务通道（VIP 客服、优先售后），提升留存率
- 针对潜力客户设计"升级路径"：设置阶梯式消费奖励，引导其向高价值客户转化
- 对流失风险客户建立 30 天静默预警机制，自动触发 win-back 优惠券

**预期效果**：高价值客户留存率提升 10%，潜力→高价值转化率提升 5%

**风险提示**：优惠券成本需要做 ROI 测算，避免补贴过度侵蚀利润；建议先用小批量 A/B 测试确定最优面额
""")
        rec_id += 1

        parts.append(f"""### 建议{rec_id}：建立退货监控与预警机制

**背景**：当前整体退货率为 {overall_return_rate:.1f}%，{'已超过警戒线' if overall_return_rate >= 5 else '在可控范围内，但需持续监控'}。

**建议措施**：
- 按品类 × 区域双维度建立退货率热力图，定位高退货组合
- 对退货率 > 10% 的品类，逐单分析退货原因（质量问题 / 描述不符 / 物流损坏 / 无理由）
- 优化高风险品类的商品详情页（增加实拍图、详细规格参数、尺寸对照表）

**预期效果**：3-6 个月内将整体退货率降低 1-3 个百分点

**风险提示**：改善商品描述需要运营团队配合，建议先在 1-2 个高危品类试点
""")
        rec_id += 1

        parts.append(f"""### 建议{rec_id}：构建数据驱动决策仪表盘

**背景**：当前分析基于静态数据快照，缺乏实时监控能力。

**建议措施**：
- 搭建关键指标实时看板（销售额、退货率、客户活跃度、利润率），设置异常自动告警
- 建立周度数据复盘机制：每周一自动生成上周经营简报，发给管理层
- 引入 A/B 实验框架：所有运营策略变更必须先通过小流量 A/B 测试验证效果

**预期效果**：决策响应速度从"月级"提升到"周级"，策略迭代效率提升 50% 以上

**风险提示**：数据基础设施需要持续投入，建议分阶段建设，先聚焦最高 ROI 的 3-5 个核心指标
""")
        rec_id += 1

        parts.append(f"""### 建议{rec_id}：深耕区域市场，挖掘增长第二曲线

**背景**：当前销售存在区域集中度，头部区域可能贡献了大部分销售额。

**建议措施**：
- 对高渗透区域：增加 SKU 丰富度、提升配送时效（次日达/当日达），巩固优势
- 对低渗透但有增长趋势的区域：分析用户画像差异，推出区域定制化商品组合
- 对空白区域：评估物流覆盖能力，制定轻资产进入策略（如前置仓合作）

**预期效果**：新区域 6 个月内贡献增量销售额 10-15%

**风险提示**：区域扩张需要物流和仓储配合，建议先做小规模试点验证单位经济模型
""")

    if section in ("all",):
        # 总结章节（仅 all 模式）
        parts.append("""## 五、总结与展望

### 本期核心发现

1. **数据资产健康**：数据集覆盖完整的交易链路，具备进行深度分析和建模的基础
2. **客户分层明显**：RFM 分群呈现出差异化的行为模式，为精准运营提供了明确方向
3. **品类和区域存在优化空间**：通过品类组合优化和区域深耕，有明确的收入增长和利润提升路径

### 下阶段重点关注

1. **客户资产化运营**：从"流量思维"转向"客户资产思维"，关注 LTV 和 CAC 的比值优化
2. **数据驱动决策闭环**：建立"监控→洞察→策略→验证"的完整闭环，让数据分析真正驱动业务决策
3. **AI 能力持续深化**：在现有预测模型基础上，逐步引入推荐系统、动态定价、智能客服等 AI 应用

> 💡 **一句话总结**：数据基础设施已就绪，当前的核心任务是从"看数据"进阶到"用数据"，将分析洞察转化为可衡量的业务增长。
""")

    return "\n".join(parts)


# ═══════════════════════════════════════════════════════════
# PDF 报告生成（核心）
# ═══════════════════════════════════════════════════════════

class PDFReportGenerator:
    """使用 fpdf2 生成 PDF 报告 — 支持中文、正式封面、表格"""

    def __init__(self):
        self.font_path = _find_chinese_font()
        self.serif_path = _find_serif_font()
        self.font_name = "CJK"
        self.font_bold = "CJKB"
        self.font_serif = "CJKS"
        self._fonts_ok = False

    def _setup_fonts(self, pdf):
        """注册中文字体，同时注册常规体和衬线体"""
        if not self.font_path or not os.path.exists(self.font_path):
            return False

        try:
            # 主字体（常规 + 粗体）
            pdf.add_font(self.font_name, "", self.font_path, uni=True)
            pdf.add_font(self.font_bold, "", self.font_path, uni=True)  # fpdf2 不支持 style，用不同 family name

            # 衬线字体（封面用）
            if self.serif_path and os.path.exists(self.serif_path) and self.serif_path != self.font_path:
                pdf.add_font(self.font_serif, "", self.serif_path, uni=True)
            else:
                self.font_serif = self.font_name  # 降级

            self._fonts_ok = True
            return True
        except Exception as e:
            print(f"[PDF] 字体注册失败: {e}")
            self._fonts_ok = False
            return False

    def _ensure_font(self, pdf):
        """确保字体可用，否则抛出清晰错误"""
        if not self._fonts_ok:
            raise RuntimeError(
                "PDF 中文字体加载失败。请确保系统安装了微软雅黑（msyh.ttc）或黑体（simhei.ttf）。\n"
                "字体路径：C:/Windows/Fonts/"
            )

    def _draw_table(self, pdf, headers: list, rows: list, col_widths: list = None, font_size: int = 8):
        """绘制带边框的正式表格"""
        CONTENT_WIDTH = 170
        if col_widths is None:
            # 平均分配
            col_widths = [CONTENT_WIDTH / len(headers)] * len(headers)

        # 表头
        pdf.set_font(self.font_name, "", font_size)
        pdf.set_fill_color(240, 244, 255)  # 浅蓝底
        for i, (header, w) in enumerate(zip(headers, col_widths)):
            header = str(header).replace("**", "")
            pdf.cell(w, 7, header, border=1, fill=True, align="C")
        pdf.ln()

        # 数据行
        pdf.set_fill_color(255, 255, 255)
        for ri, row in enumerate(rows):
            if ri % 2 == 1:
                pdf.set_fill_color(248, 249, 252)  # 交替灰白行
            else:
                pdf.set_fill_color(255, 255, 255)

            # 计算最大行高
            max_lines = 1
            for i, (cell, w) in enumerate(zip(row, col_widths)):
                text = str(cell) if cell is not None else ""
                text = text.replace("**", "")
                # 估算需要多少行
                char_width = font_size * 0.5  # 中文字符宽度估算
                chars_per_line = max(1, int((w - 2) / char_width))
                lines_needed = max(1, -(-len(text) // chars_per_line))  # ceil division
                max_lines = max(max_lines, lines_needed)

            row_height = max(7, max_lines * 5 + 2)

            # 检查是否需要换页
            if pdf.get_y() + row_height > 270:
                pdf.add_page()

            y_before = pdf.get_y()
            for i, (cell, w) in enumerate(zip(row, col_widths)):
                text = str(cell) if cell is not None else ""
                text = text.replace("**", "")
                x_before = pdf.get_x()
                pdf.multi_cell(w, 5, text, border=0, align="C" if ri > 0 else "C")
                pdf.set_xy(x_before + w, y_before)

            # 绘制该行的边框线
            for i, w in enumerate(col_widths):
                x = pdf.l_margin + sum(col_widths[:i])
                pdf.rect(x, y_before, w, row_height, style="D")

            pdf.set_xy(pdf.l_margin, y_before + row_height)

        pdf.ln(4)

    def generate(
        self,
        output_path: str,
        narrative: str,
        png_paths: dict,
        data_summary: dict,
        selected_sections: list = None,
        title: str = "电商数据分析报告",
    ) -> str:
        from fpdf import FPDF

        if selected_sections is None:
            selected_sections = [s["key"] for s in REPORT_SECTIONS if s["default"]]

        pdf = FPDF(orientation="P", unit="mm", format="A4")
        pdf.set_auto_page_break(auto=True, margin=20)

        self._setup_fonts(pdf)

        now_str = datetime.now().strftime("%Y年%m月%d日 %H:%M")
        CONTENT_WIDTH = 170

        # ═══════════════════════════════════════
        # 封面
        # ═══════════════════════════════════════
        pdf.add_page()

        if self._fonts_ok:
            # 顶部装饰线
            pdf.set_draw_color(15, 30, 60)
            pdf.set_line_width(0.8)
            pdf.line(20, 40, 190, 40)

            pdf.ln(35)

            # 主标题
            pdf.set_font(self.font_name, "", 28)
            pdf.set_text_color(15, 30, 60)
            pdf.cell(0, 16, title, new_x="LMARGIN", new_y="NEXT", align="C")
            pdf.ln(6)

            # 副标题
            pdf.set_font(self.font_serif if self.font_serif != self.font_name else self.font_name, "", 15)
            pdf.set_text_color(80, 100, 140)
            pdf.cell(0, 10, "电商经营数据深度分析报告", new_x="LMARGIN", new_y="NEXT", align="C")
            pdf.ln(10)

            # 分隔装饰
            pdf.set_draw_color(15, 30, 60)
            pdf.set_line_width(0.4)
            pdf.line(60, pdf.get_y(), 150, pdf.get_y())
            pdf.ln(14)

            # 信息区
            pdf.set_font(self.font_name, "", 12)
            pdf.set_text_color(60, 70, 90)
            info_items = [
                f"生成时间：{now_str}",
                "分析引擎：Ollama + Qwen2.5 + LangChain Agent",
                "技术框架：FLAML AutoML + Plotly 可视化 + fpdf2 排版",
                "数据来源：电商销售数据集（经 ETL 管道预处理）",
            ]
            for item in info_items:
                pdf.cell(0, 9, item, new_x="LMARGIN", new_y="NEXT", align="C")

            pdf.ln(14)

            # 底部装饰线
            pdf.set_draw_color(15, 30, 60)
            pdf.set_line_width(0.8)
            pdf.line(20, pdf.get_y(), 190, pdf.get_y())

            # 底部信息
            pdf.ln(10)
            pdf.set_font(self.font_name, "", 9)
            pdf.set_text_color(120, 130, 150)
            pdf.cell(0, 6, "本报告由商务智能 AI 分析平台自动生成", new_x="LMARGIN", new_y="NEXT", align="C")
            pdf.cell(0, 6, "Confidential · 仅供内部决策参考", new_x="LMARGIN", new_y="NEXT", align="C")
        else:
            pdf.set_font("Helvetica", "B", 24)
            pdf.set_text_color(0, 0, 0)
            pdf.ln(40)
            pdf.cell(0, 15, "E-commerce Data Analysis Report", new_x="LMARGIN", new_y="NEXT", align="C")
            pdf.ln(10)
            pdf.set_font("Helvetica", "", 11)
            pdf.cell(0, 8, f"Generated: {now_str}", new_x="LMARGIN", new_y="NEXT", align="C")
            pdf.cell(0, 8, "(Chinese font not found. Install Microsoft YaHei for full support.)", new_x="LMARGIN", new_y="NEXT", align="C")

        pdf.ln(12)

        # 数据摘要卡片
        if self._fonts_ok:
            pdf.set_font(self.font_name, "", 11)
            pdf.set_text_color(40, 50, 70)
            items = [
                f"数据规模：{data_summary.get('total_rows', 'N/A'):,} 行（有效订单 {data_summary.get('valid_rows', 0):,} 笔）  |  "
                f"总销售额：¥{data_summary.get('total_sales', 0):,.0f}  |  "
                f"日期范围：{data_summary.get('date_range', 'N/A')}",
            ]
            for item in items:
                pdf.cell(0, 8, item, new_x="LMARGIN", new_y="NEXT", align="C")

        # 只保留叙事里真实存在的章节，避免空章节/错页
        section_markers = {
            "overview": ["一、数据概览", "数据概览"],
            "customer": ["二、客户分析", "客户分析"],
            "sales": ["三、销售分析", "销售分析"],
            "models": ["模型结果", "AutoML"],
            "features": ["特征洞察", "特征重要性", "特征重要度"],
            "insights": ["四、综合业务建议", "综合业务建议", "四、综合建议"],
            "summary": ["五、总结与展望", "总结与展望"],
        }
        selected_sections = [
            k for k in selected_sections
            if k in section_markers and _extract_section(narrative, section_markers[k])
        ]

        # ═══════════════════════════════════════
        # 目录
        # ═══════════════════════════════════════
        pdf.add_page()
        if self._fonts_ok:
            pdf.set_text_color(15, 30, 60)
            pdf.set_font(self.font_name, "", 20)
            pdf.cell(0, 14, "目  录", new_x="LMARGIN", new_y="NEXT", align="C")
            pdf.ln(8)

            # 装饰线
            pdf.set_draw_color(15, 30, 60)
            pdf.set_line_width(0.3)
            pdf.line(60, pdf.get_y(), 150, pdf.get_y())
            pdf.ln(10)

            pdf.set_font(self.font_name, "", 12)
            pdf.set_text_color(50, 60, 80)
            section_labels = {s["key"]: s["label"] for s in REPORT_SECTIONS}
            for i, key in enumerate(selected_sections, 1):
                label = section_labels.get(key, key)
                # 用点线连接
                dots = "." * (50 - len(label) - len(str(i)))
                pdf.cell(0, 10, f"  {i}.  {label}  {dots}", new_x="LMARGIN", new_y="NEXT")

        # ═══════════════════════════════════════
        # 正文章节
        # ═══════════════════════════════════════
        first_section = True
        for key in selected_sections:
            if key not in section_markers:
                continue

            markers = section_markers[key]
            section_text = _extract_section(narrative, markers)
            if not section_text or not self._fonts_ok:
                continue

            if first_section or pdf.get_y() > 150:
                pdf.add_page()
            else:
                pdf.ln(8)
            first_section = False

            # 章节标题
            label = {s["key"]: s["label"] for s in REPORT_SECTIONS}.get(key, key)
            if self._fonts_ok:
                pdf.set_text_color(15, 30, 60)
                pdf.set_font(self.font_name, "", 18)
                pdf.cell(0, 12, label, new_x="LMARGIN", new_y="NEXT")
                pdf.set_draw_color(15, 30, 60)
                pdf.set_line_width(0.5)
                pdf.line(pdf.l_margin, pdf.get_y() + 1, pdf.l_margin + CONTENT_WIDTH, pdf.get_y() + 1)
                pdf.ln(6)
                pdf.set_text_color(30, 40, 60)

            # 图表放在章节开头，避免正文结束后只剩一张图
            chart_map = {
                "overview": "sales_trend",
                "customer": "rfm_scatter",
                "sales": "category_pie",
                "models": None,
                "features": None,
                "insights": "profit",
                "summary": None,
            }
            chart_key = chart_map.get(key)
            section_chart_done = False
            if chart_key and chart_key in png_paths and os.path.exists(png_paths[chart_key]):
                try:
                    from PIL import Image as _PILImage
                    with _PILImage.open(png_paths[chart_key]) as _im:
                        _w, _h = _im.size
                    img_w = min(160.0, (54.0 if key == "overview" else 70.0) * _w / max(_h, 1))
                    pdf.image(png_paths[chart_key], x=(210 - img_w) / 2, w=img_w)
                    pdf.ln(2)
                    section_chart_done = True
                except Exception as e:
                    if self._fonts_ok:
                        pdf.set_font(self.font_name, "", 9)
                        pdf.set_text_color(150, 50, 50)
                        pdf.cell(0, 6, f"(图表嵌入失败: {e})", new_x="LMARGIN", new_y="NEXT")

            if section_text:
                pdf.set_font(self.font_name, "", 10)

                # 收集表格数据以便后续渲染
                table_buffer = []

                for line in section_text.split("\n"):
                    line = line.strip()
                    if not line:
                        # 先 flush 表格
                        if table_buffer:
                            self._render_table_buffer(pdf, table_buffer)
                            table_buffer = []
                        pdf.ln(2)
                        continue

                    # 处理子标题 ###
                    if line.startswith("### "):
                        if table_buffer:
                            self._render_table_buffer(pdf, table_buffer)
                            table_buffer = []
                        pdf.ln(3)
                        pdf.set_font(self.font_name, "", 13)
                        pdf.set_text_color(40, 55, 85)
                        clean_line = _strip_markdown(line[4:])
                        pdf.cell(CONTENT_WIDTH, 7, clean_line, new_x="LMARGIN", new_y="NEXT")
                        pdf.set_font(self.font_name, "", 10)
                        pdf.set_text_color(30, 40, 60)
                        pdf.ln(2)
                        continue

                    # 处理引用 >
                    if line.startswith("> "):
                        if table_buffer:
                            self._render_table_buffer(pdf, table_buffer)
                            table_buffer = []
                        pdf.set_font(self.font_name, "", 9)
                        pdf.set_text_color(80, 80, 100)
                        pdf.set_fill_color(245, 247, 250)
                        clean_line = _strip_markdown(line[2:])
                        try:
                            pdf.set_x(pdf.l_margin + 4)
                            pdf.multi_cell(CONTENT_WIDTH - 8, 5, clean_line, align="L", fill=True)
                        except Exception:
                            pass
                        pdf.set_text_color(30, 40, 60)
                        pdf.set_font(self.font_name, "", 10)
                        pdf.ln(2)
                        continue

                    # 处理表格行 — 收集到 buffer
                    if line.startswith("|"):
                        cells = [c.strip() for c in line.split("|") if c.strip()]
                        if cells and all(c.startswith("-") or c.startswith(":") or set(c) <= {"-", ":", " "} for c in cells):
                            continue  # 分隔行跳过
                        if cells:
                            table_buffer.append(cells)
                        continue

                    # 非表格行：先 flush 表格 buffer
                    if table_buffer:
                        self._render_table_buffer(pdf, table_buffer)
                        table_buffer = []

                    # 列表项
                    if line.startswith("- ") or line.startswith("* "):
                        pdf.set_font(self.font_name, "", 9)
                        clean_line = _strip_markdown(line[2:])
                        try:
                            pdf.set_x(pdf.l_margin + 2)
                            pdf.multi_cell(CONTENT_WIDTH - 4, 5, "• " + clean_line, align="L")
                        except Exception:
                            pass
                        pdf.set_font(self.font_name, "", 10)
                        continue

                    # 编号列表
                    import re as _re
                    ol_match = _re.match(r'^(\d+)\.\s+(.+)$', line)
                    if ol_match:
                        pdf.set_font(self.font_name, "", 9)
                        clean_line = _strip_markdown(ol_match.group(2))
                        try:
                            pdf.set_x(pdf.l_margin + 2)
                            pdf.multi_cell(CONTENT_WIDTH - 4, 5, f"{ol_match.group(1)}. {clean_line}", align="L")
                        except Exception:
                            pass
                        pdf.set_font(self.font_name, "", 10)
                        continue

                    # 普通段落
                    clean_line = _strip_markdown(line)
                    if not clean_line:
                        continue

                    # 加粗检测
                    is_bold = bool(_re.search(r'\*\*(.+?)\*\*', line))
                    if is_bold:
                        pdf.set_font(self.font_name, "", 11)
                    try:
                        pdf.multi_cell(CONTENT_WIDTH, 5.5, clean_line, align="L")
                    except Exception:
                        clean_line = clean_line[:120] + "..."
                        pdf.multi_cell(CONTENT_WIDTH, 5.5, clean_line, align="L")
                    if is_bold:
                        pdf.set_font(self.font_name, "", 10)

                # 最后 flush 表格
                if table_buffer:
                    self._render_table_buffer(pdf, table_buffer)

            # 图表已在章节开头嵌入

        # ═══════════════════════════════════════
        # 尾注（仅当末页仍有空间时，不单独占页）
        # ═══════════════════════════════════════
        if self._fonts_ok and pdf.get_y() < 200:
            pdf.ln(8)
            pdf.set_font(self.font_name, "", 9)
            pdf.set_text_color(100, 110, 130)
            pdf.cell(0, 6, f"— 报告结束 · 生成时间 {now_str} —", new_x="LMARGIN", new_y="NEXT", align="C")

        # ── 保存 ──
        pdf.output(output_path)
        return output_path

    def _render_table_buffer(self, pdf, table_buffer):
        """将表格 buffer 渲染为正式带边框表格"""
        if not table_buffer or len(table_buffer) < 1:
            return

        headers = table_buffer[0]
        rows = table_buffer[1:] if len(table_buffer) > 1 else []

        # 过滤掉看起来不像数据的行
        valid_rows = []
        for row in rows:
            if len(row) == len(headers) and not all(
                set(c) <= {"-", ":", " "} or c in ("", "-") for c in row
            ):
                valid_rows.append(row)

        if not valid_rows:
            return

        # 计算列宽
        CONTENT_WIDTH = 170
        col_widths = [CONTENT_WIDTH / len(headers)] * len(headers)

        # 检查是否需要换页
        estimated_height = (len(valid_rows) + 1) * 7 + 10
        if pdf.get_y() + estimated_height > 270:
            pdf.add_page()

        self._draw_table(pdf, headers, valid_rows, col_widths, font_size=8)
        pdf.ln(2)


def _strip_markdown(text: str) -> str:
    """去除行内 Markdown 标记，保留纯文本"""
    import re as _re
    text = _re.sub(r'\*\*(.+?)\*\*', r'\1', text)   # 加粗
    text = _re.sub(r'`([^`]+)`', r'\1', text)        # 行内代码
    text = _re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)  # 链接
    text = text.lstrip("#-*> ").strip()
    return text


def _extract_section(narrative: str, markers: list) -> str:
    """从叙事文本中提取指定章节"""
    lines = narrative.split("\n")
    start_idx = None
    end_idx = None

    for i, line in enumerate(lines):
        if start_idx is None:
            for marker in markers[:1]:
                if marker in line:
                    start_idx = i
                    break
        elif start_idx is not None:
            for marker in markers[1:]:
                if marker in line and i > start_idx + 1:
                    end_idx = i
                    break
            if end_idx:
                break
            # 检测到下一个 ## 标题
            if line.strip().startswith("## ") and i > start_idx + 1:
                end_idx = i
                break

    if start_idx is not None:
        end_idx = end_idx or len(lines)
        return "\n".join(lines[start_idx:end_idx]).strip()
    return ""


# ═══════════════════════════════════════════════════════════
# Markdown 报告生成
# ═══════════════════════════════════════════════════════════

def generate_markdown_report(
    narrative: str,
    data_summary: dict,
    selected_sections: list = None,
    title: str = "电商数据分析报告",
) -> str:
    """
    生成 Markdown 格式报告

    Returns:
        Markdown 字符串
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    lines = [
        f"# {title}",
        "",
        f"> 🤖 由商务智能 AI 分析平台自动生成 | {now}",
        "",
        "---",
        "",
    ]

    # 数据摘要表格
    lines.append("## 关键指标速览\n")
    lines.append("| 指标 | 值 |")
    lines.append("|------|-----|")
    lines.append(f"| 数据规模 | {data_summary.get('total_rows', 'N/A'):,} 行（有效订单 {data_summary.get('valid_rows', 0):,} 笔） |")
    lines.append(f"| 总销售额 | ¥{data_summary.get('total_sales', 0):,.0f} |")
    lines.append(f"| 日期范围 | {data_summary.get('date_range', 'N/A')} |")
    if data_summary.get("total_profit"):
        lines.append(f"| 总利润 | ¥{data_summary.get('total_profit', 0):,.0f} |")
    if data_summary.get("overall_return_rate") is not None:
        lines.append(f"| 整体退货率 | {data_summary['overall_return_rate']:.1f}% |")
    lines.append("")
    lines.append("---\n")

    # LLM 叙事文本
    lines.append(narrative)
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append(f"*报告由 AI 自动生成，如有疑问请核实原始数据。*")

    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════
# HTML 报告生成（预览用）
# ═══════════════════════════════════════════════════════════

def generate_html_report(
    narrative: str,
    png_paths: dict,
    data_summary: dict,
    selected_sections: list = None,
    title: str = "电商数据分析报告",
    embed_images: bool = True,
    chart_html_dir: str = None,
) -> str:
    """
    生成 HTML 格式报告（含嵌入图表，用于 Gradio 预览）

    Returns:
        HTML 字符串
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 图表 base64 编码
    chart_embeds = {}
    if embed_images:
        for key, path in png_paths.items():
            if os.path.exists(path):
                with open(path, "rb") as f:
                    chart_embeds[key] = base64.b64encode(f.read()).decode("utf-8")

    # 将 Markdown 叙事转为基础 HTML
    narrative_html = _markdown_to_html(narrative)

    # 数据摘要卡片
    cards_html = ""
    items = [
        ("📋 数据规模", f"{data_summary.get('total_rows', 'N/A'):,} 行", "#1a73e8"),
        ("💰 总销售额", f"¥{data_summary.get('total_sales', 0):,.0f}", "#34a853"),
        ("📅 日期范围", data_summary.get('date_range', 'N/A'), "#9334e6"),
    ]
    if data_summary.get("overall_return_rate") is not None:
        items.append(("📦 退货率", f"{data_summary['overall_return_rate']:.1f}%", "#ea4335"))
    if data_summary.get("total_profit"):
        items.append(("📈 总利润", f"¥{data_summary.get('total_profit', 0):,.0f}", "#0097a7"))

    for label, value, color in items:
        cards_html += f"""
        <div style="flex:1;min-width:120px;background:#fff;border-radius:10px;padding:14px 16px;
                    box-shadow:0 1px 4px rgba(0,0,0,0.06);border-left:3px solid {color};text-align:center;">
            <div style="font-size:11px;color:#5a6475;margin-bottom:4px;">{label}</div>
            <div style="font-size:18px;font-weight:700;color:#1a1a2e;">{value}</div>
        </div>"""

    # 图表 HTML
    chart_section_map = {
        "sales_trend": "销售额趋势",
        "category_pie": "品类销售占比",
        "region_bar": "地区销售分布",
        "rfm_scatter": "RFM 客户分群",
        "return_rate": "退货率分析",
        "feature_importance": "特征重要性",
        "profit": "利润分析",
    }
    charts_html = ""
    for key, label in chart_section_map.items():
        if key in chart_embeds:
            charts_html += f"""
            <div style="margin-bottom:24px;">
                <h3 style="color:#1a1a2e;font-size:16px;margin-bottom:8px;">{label}</h3>
                <img src="data:image/png;base64,{chart_embeds[key]}"
                     style="max-width:100%;border-radius:8px;box-shadow:0 2px 8px rgba(0,0,0,0.08);"
                     alt="{label}" />
            </div>"""
            continue

        # PNG 导出失败（如 kaleido/Chrome 不可用）时，回退到内联 Plotly HTML
        fallback_file = os.path.join(chart_html_dir, f"{key}.html") if chart_html_dir else None
        if fallback_file and os.path.exists(fallback_file):
            with open(fallback_file, "r", encoding="utf-8") as f:
                inline_html = f.read()
            charts_html += f"""
            <div style="margin-bottom:24px;">
                <h3 style="color:#1a1a2e;font-size:16px;margin-bottom:8px;">{label}</h3>
                <iframe srcdoc="{html_lib.escape(inline_html, quote=True)}"
                        title="{label}" loading="lazy"
                        style="width:100%;height:520px;border:0;border-radius:8px;
                               box-shadow:0 2px 8px rgba(0,0,0,0.08);background:#fff;"></iframe>
            </div>"""
            continue

        charts_html += f"""
            <div style="margin-bottom:24px;padding:24px;border-radius:8px;background:#f7f8fb;
                        color:#9aa5b4;text-align:center;font-size:13px;">
                {label}：图表渲染不可用（未找到 PNG 或 HTML 备用图）
            </div>"""

    if not charts_html.strip():
        charts_html = ('<div style="padding:24px;border-radius:8px;background:#f7f8fb;'
                       'color:#9aa5b4;text-align:center;font-size:13px;">暂无可用图表数据</div>')

    html = f"""<style>
    .report-wrapper {{
        font-family: 'Microsoft YaHei', 'PingFang SC', 'Segoe UI', system-ui, sans-serif;
        max-width: 900px;
        margin: 0 auto;
        padding: 24px 20px;
        background: #f5f6fa;
        color: #1a1a2e;
        line-height: 1.7;
        box-sizing: border-box;
    }}
    .report-wrapper * {{
        box-sizing: border-box;
    }}
    .report-wrapper img {{
        max-width: 100%;
        height: auto;
    }}
    .report-header {{
        background: linear-gradient(135deg, #1a1a2e, #16213e, #0f3460);
        color: #fff;
        border-radius: 16px;
        padding: 32px 40px;
        margin-bottom: 28px;
    }}
    .report-header h1 {{
        font-size: 26px;
        margin: 0 0 6px 0;
        color: #fff;
    }}
    .report-header .meta {{
        font-size: 13px;
        color: rgba(255,255,255,0.6);
    }}
    .cards-row {{
        display: flex;
        flex-wrap: wrap;
        gap: 12px;
        margin-bottom: 28px;
    }}
    .section {{
        background: #fff;
        border-radius: 12px;
        padding: 24px 28px;
        margin-bottom: 20px;
        box-shadow: 0 1px 4px rgba(0,0,0,0.06);
    }}
    .section h2 {{
        font-size: 18px;
        color: #1a1a2e;
        margin-top: 0;
        padding-bottom: 10px;
        border-bottom: 1px solid #f0f2f6;
    }}
    .section h3 {{
        font-size: 15px;
        color: #344054;
        margin-top: 16px;
    }}
    table {{
        width: 100%;
        border-collapse: collapse;
        font-size: 13px;
        margin: 12px 0;
    }}
    th {{
        background: #f0f4ff;
        padding: 8px 12px;
        text-align: left;
        font-weight: 600;
    }}
    td {{
        padding: 8px 12px;
        border-bottom: 1px solid #f0f2f6;
    }}
    img {{
        max-width: 100%;
        border-radius: 8px;
        box-shadow: 0 2px 8px rgba(0,0,0,0.08);
        margin: 8px 0;
        height: auto;
    }}
    .footer {{
        text-align: center;
        color: #9aa5b4;
        font-size: 12px;
        margin-top: 32px;
        padding-top: 16px;
        border-top: 1px solid #edf0f5;
    }}
</style>
<div class="report-wrapper">
<div class="report-header">
    <h1>{title}</h1>
    <p class="meta">🤖 商务智能 AI 分析平台 · 自动生成 · {now}</p>
</div>

<div class="cards-row">{cards_html}</div>

<div class="section">
    {narrative_html}
</div>

<div class="section">
    <h2>📊 可视化图表</h2>
    {charts_html}
</div>

<div class="footer">
    <p>本报告由 AI 自动生成，具体数字请以原始数据为准 | 商务智能综合实习 · AI 模块</p>
</div>
</div>"""

    return html


def _markdown_to_html(md_text: str) -> str:
    """简易 Markdown → HTML 转换 — 支持标题/表格/列表/加粗/引用/分隔线"""
    import re

    lines = md_text.split("\n")
    html_lines = []
    in_ul = False
    in_ol = False
    in_table = False
    table_rows = []

    def _close_lists():
        nonlocal in_ul, in_ol
        if in_ul:
            html_lines.append("</ul>")
            in_ul = False
        if in_ol:
            html_lines.append("</ol>")
            in_ol = False

    def _close_table():
        nonlocal in_table, table_rows
        if in_table and table_rows:
            html_lines.append('<table class="md-table">')
            for ri, row in enumerate(table_rows):
                tag = "th" if ri == 0 else "td"
                html_lines.append("<tr>")
                for cell in row:
                    cell_clean = _format_inline(cell.strip())
                    html_lines.append(f"<{tag}>{cell_clean}</{tag}>")
                html_lines.append("</tr>")
            html_lines.append("</table>")
        in_table = False
        table_rows = []

    def _format_inline(text: str) -> str:
        """处理行内格式：**加粗**、`代码`、> 引用标记"""
        # 加粗 **text**
        text = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', text)
        # 行内代码 `text`
        text = re.sub(r'`([^`]+)`', r'<code>\1</code>', text)
        return text

    for line in lines:
        stripped = line.strip()

        # 空行 → 关闭所有块级元素
        if not stripped:
            _close_lists()
            _close_table()
            continue

        # 引用块 >
        if stripped.startswith("> "):
            _close_lists()
            _close_table()
            html_lines.append(f"<blockquote>{_format_inline(stripped[2:])}</blockquote>")
            continue

        # 分隔线 ---
        if stripped == "---" or stripped == "***":
            _close_lists()
            _close_table()
            html_lines.append("<hr>")
            continue

        # 标题
        if stripped.startswith("#### "):
            _close_lists()
            _close_table()
            html_lines.append(f"<h4>{_format_inline(stripped[5:])}</h4>")
            continue
        if stripped.startswith("### "):
            _close_lists()
            _close_table()
            html_lines.append(f"<h3>{_format_inline(stripped[4:])}</h3>")
            continue
        if stripped.startswith("## "):
            _close_lists()
            _close_table()
            html_lines.append(f"<h2>{_format_inline(stripped[3:])}</h2>")
            continue

        # 表格行
        if "|" in stripped and stripped.startswith("|"):
            _close_lists()
            # 跳过纯分隔行 (|---|---|)
            if re.match(r'^[\|\s\-:]+$', stripped):
                continue
            cells = [c for c in stripped.split("|")]
            # 去掉首尾空元素
            if cells and cells[0] == "":
                cells = cells[1:]
            if cells and cells[-1] == "":
                cells = cells[:-1]
            table_rows.append(cells)
            in_table = True
            continue

        # 有序列表 (数字. 开头)
        ol_match = re.match(r'^(\d+)\.\s+(.+)$', stripped)
        if ol_match:
            _close_table()
            if in_ul:
                html_lines.append("</ul>")
                in_ul = False
            if not in_ol:
                html_lines.append("<ol>")
                in_ol = True
            html_lines.append(f"<li>{_format_inline(ol_match.group(2))}</li>")
            continue

        # 无序列表
        if stripped.startswith("- ") or stripped.startswith("* "):
            _close_table()
            if in_ol:
                html_lines.append("</ol>")
                in_ol = False
            if not in_ul:
                html_lines.append("<ul>")
                in_ul = True
            html_lines.append(f"<li>{_format_inline(stripped[2:])}</li>")
            continue

        # 普通段落
        _close_lists()
        _close_table()
        html_lines.append(f"<p>{_format_inline(stripped)}</p>")

    # 收尾
    _close_lists()
    _close_table()

    return "\n".join(html_lines)


# ═══════════════════════════════════════════════════════════
# 一站式报告生成入口
# ═══════════════════════════════════════════════════════════

def generate_full_report(
    data_dir: str = None,
    output_dir: str = None,
    sections: list = None,
    use_llm: bool = True,
    progress_callback=None,
) -> dict:
    """
    一站式生成完整报告

    Args:
        data_dir: 数据目录
        output_dir: 输出目录
        sections: 选中的章节列表，默认全部
        use_llm: 是否使用 LLM 生成叙事
        progress_callback: 进度回调 (msg: str) -> None

    Returns:
        dict: {
            "pdf_path": str,
            "markdown": str,
            "html": str,
            "data_summary": dict,
            "narrative": str,
            "png_paths": dict,
        }
    """
    if output_dir is None:
        import tempfile
        output_dir = tempfile.mkdtemp(prefix="report_")

    os.makedirs(output_dir, exist_ok=True)

    def log(msg):
        print(msg)
        if progress_callback:
            progress_callback(msg)

    if sections is None:
        sections = [s["key"] for s in REPORT_SECTIONS if s["default"]]

    # 1. 采集数据
    log("📊 采集分析数据...")
    collector = ReportDataCollector(data_dir)
    data_summary = collector.get_summary()

    if collector.has_data:
        log(f"  ✅ {data_summary.get('total_rows', 0):,} 行数据已加载")

    # 2. 生成图表 PNG
    log("📈 生成可视化图表 PNG...")
    try:
        png_paths = export_all_charts_as_png(data_dir=data_dir, output_dir=output_dir)
        log(f"  ✅ {len(png_paths)} 张图表已导出")
    except Exception as e:
        log(f"  ⚠️ 图表导出失败: {e}")
        png_paths = {}

    # 3. LLM 叙事
    if use_llm:
        log("🤖 调用 LLM 生成叙事文本...")
        try:
            narrative = generate_narrative(data_summary, section="all")
            log(f"  ✅ 叙事文本已生成 ({len(narrative)} 字符)")
        except Exception as e:
            log(f"  ⚠️ LLM 调用失败: {e}，使用备用模板")
            narrative = _fallback_narrative(data_summary, "all")
    else:
        log("📝 使用备用模板生成叙事...")
        narrative = _fallback_narrative(data_summary, "all")

    # 4. 生成 PDF
    log("📄 生成 PDF 报告...")
    pdf_path = os.path.join(output_dir, "analysis_report.pdf")
    try:
        pdf_gen = PDFReportGenerator()
        pdf_gen.generate(pdf_path, narrative, png_paths, data_summary, sections)
        log(f"  ✅ PDF 已保存: {pdf_path}")
    except Exception as e:
        log(f"  ❌ PDF 生成失败: {e}")
        import traceback
        log(traceback.format_exc())
        pdf_path = None

    # 5. 生成 Markdown
    log("📝 生成 Markdown 报告...")
    md_text = generate_markdown_report(narrative, data_summary, sections)
    md_path = os.path.join(output_dir, "analysis_report.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md_text)
    log(f"  ✅ Markdown 已保存: {md_path}")

    # 6. 生成 HTML
    log("🌐 生成 HTML 报告...")
    html_text = generate_html_report(narrative, png_paths, data_summary, sections,
                                     chart_html_dir=output_dir)
    html_path = os.path.join(output_dir, "analysis_report.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html_text)
    log(f"  ✅ HTML 已保存: {html_path}")

    log("\n🎉 报告生成完成！")

    return {
        "pdf_path": pdf_path,
        "markdown": md_text,
        "markdown_path": md_path,
        "html": html_text,
        "html_path": html_path,
        "data_summary": data_summary,
        "narrative": narrative,
        "png_paths": png_paths,
        "output_dir": output_dir,
    }


if __name__ == "__main__":
    print("=" * 60)
    print("  报告生成模块测试")
    print("=" * 60)

    result = generate_full_report(use_llm=False)

    print(f"\nPDF: {result.get('pdf_path', 'N/A')}")
    print(f"Markdown: {result.get('markdown_path', 'N/A')}")
    print(f"HTML: {result.get('html_path', 'N/A')}")
    print(f"图表: {len(result.get('png_paths', {}))} 张")

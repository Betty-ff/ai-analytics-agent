# -*- coding: utf-8 -*-
"""报告数据采集器与章节配置。"""
from __future__ import annotations

import json
import os
import warnings
from typing import Optional

import numpy as np
import pandas as pd

from app.analytics.auto_pipeline import normalize_return_series, profit_is_available
from app.analytics.visualization_module import _load_data

warnings.filterwarnings("ignore")

REPORT_SECTIONS = [
    {"key": "overview", "label": "数据概览", "default": True},
    {"key": "customer", "label": "客户分析 (RFM)", "default": True},
    {"key": "sales", "label": "销售分析", "default": True},
    {"key": "models", "label": "模型结果 (AutoML)", "default": True},
    {"key": "features", "label": "特征洞察", "default": True},
    {"key": "insights", "label": "综合业务建议", "default": True},
    {"key": "summary", "label": "总结与展望", "default": True},
]


class ReportDataCollector:
    """采集报告所需的全部分析数据"""

    def __init__(self, data_dir: str = None, db_path: str = None):
        if data_dir is None:
            from app import config
            data_dir = config.get_artifacts_dir()
        self.data_dir = data_dir
        self.db_path = db_path
        self.df = None
        self.rfm_df = None
        self.column_map = {}
        self.model_info = {}

        self._load()

    def _load(self):
        df, rfm_df, column_map, feature_names, sales_model = _load_data(self.data_dir, db_path=self.db_path)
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
                from app.core.governed_data import governed_category_return_rates
                governed_rates = governed_category_return_rates(db_path=self.db_path)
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

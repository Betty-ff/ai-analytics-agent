"""RFM 客户分群计算。"""
from __future__ import annotations

import os
import warnings

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler

warnings.filterwarnings("ignore")

def compute_rfm(df: pd.DataFrame, column_map: dict) -> pd.DataFrame:
    """
    计算 RFM 特征并进行 K-Means 聚类

    Args:
        df: 预处理后的 DataFrame
        column_map: 列名映射

    Returns:
        含 Segment / Recency / Frequency / Monetary 列的客户分群 DataFrame
    """
    cust_col = column_map.get("customer_id")
    date_col = column_map.get("order_date")
    amount_col = column_map.get("total_amount")

    if not all([cust_col, date_col, amount_col]):
        print("⚠️ 缺少 customer_id / order_date / total_amount，跳过 RFM 分群")
        return pd.DataFrame()

    if cust_col not in df.columns or date_col not in df.columns or amount_col not in df.columns:
        print("⚠️ 关键列在数据中不存在，跳过 RFM 分群")
        return pd.DataFrame()

    # 使用已解析的日期列
    date_series = df["_order_date_parsed"] if "_order_date_parsed" in df.columns else pd.to_datetime(df[date_col], errors="coerce")

    rfm_df = df[[cust_col, date_col, amount_col]].copy()
    rfm_df["_date"] = date_series
    rfm_df = rfm_df.dropna(subset=["_date", amount_col])

    if len(rfm_df) == 0:
        print("⚠️ 有效数据为空，跳过 RFM 分群")
        return pd.DataFrame()

    # 参考日期
    ref_date = rfm_df["_date"].max() + pd.Timedelta(days=1)

    # 按客户聚合
    rfm_agg = rfm_df.groupby(cust_col).agg(
        Recency=("_date", lambda x: (ref_date - x.max()).days),
        Frequency=("_date", "count"),
        Monetary=(amount_col, "sum"),
    ).reset_index()

    if len(rfm_agg) < 4:
        print(f"⚠️ 客户数 ({len(rfm_agg)}) 不足 4，无法聚类")
        rfm_agg["Segment"] = "一般客户"
        rfm_agg["Cluster"] = 0
        return rfm_agg

    # K-Means 聚类
    scaler = StandardScaler()
    X = scaler.fit_transform(rfm_agg[["Recency", "Frequency", "Monetary"]])

    k = min(4, len(rfm_agg))
    kmeans = KMeans(n_clusters=k, random_state=42, n_init=10)
    rfm_agg["Cluster"] = kmeans.fit_predict(X)

    # 按 Monetary 均值排序分配标签
    cluster_stats = rfm_agg.groupby("Cluster")["Monetary"].mean().sort_values(ascending=False)
    label_map = {}
    labels = ["高价值客户", "潜力客户", "一般客户", "流失风险客户"]
    for i, (cluster_id, _) in enumerate(cluster_stats.items()):
        label_map[cluster_id] = labels[i] if i < len(labels) else f"分群{cluster_id}"

    rfm_agg["Segment"] = rfm_agg["Cluster"].map(label_map)

    return rfm_agg

# -*- coding: utf-8 -*-
"""把报告/图表使用的订单明细，对齐到看板与智能问数的受控口径。

背景：`default_artifacts/预处理结果.csv` 是按订单导出的宽表，`total_amount`
是订单原价合计（1,143.1 万），`profit_margin` 全为空。看板与问数走
`data/ecommerce.db` 的指标注册表：有效订单（completed / paid）GMV 994.3 万、
毛利 384.8 万。报告继续用 CSV 就会和看板打架。

这里不改原始 CSV，只在读取时按 order_id 合并数据库里的有效订单金额/毛利，
并写入 `is_valid` 标记：
  - `total_amount` 改为有效订单 GMV（无效订单为 0）
  - `profit_margin` 改为有效订单毛利（无效订单为 0）
  - `is_valid` 供报告/图表过滤退货率、订单数等分母

只在内置 `data/ecommerce.db` 且 order_id 能匹配上时启用；上传新数据/宽表
数据源保持原样，避免把两套数据强行拼接。
"""
from __future__ import annotations

from contextlib import closing
import sqlite3
from pathlib import Path

import pandas as pd

from app import config


def _order_metrics(db_path: str | Path) -> pd.DataFrame:
    query = """
        SELECT
            o.order_id,
            o.status,
            SUM(oi.quantity * oi.unit_price - oi.discount_amount) AS gmv,
            SUM(oi.quantity * (oi.unit_price - p.cost) - oi.discount_amount) AS profit
        FROM orders o
        JOIN order_items oi ON oi.order_id = o.order_id
        JOIN products p ON oi.product_id = p.product_id
        GROUP BY o.order_id, o.status
    """
    with closing(sqlite3.connect(str(db_path))) as conn:
        return pd.read_sql_query(query, conn)


def governed_category_return_rates(db_path: str | Path | None = None) -> list[dict]:
    """按品类计算有效订单退货率，与 `category_return_rate` 指标同口径。"""
    active = Path(db_path or config.get_active_db_path()).resolve()
    builtin = Path(config.ECOMMERCE_DB_PATH).resolve()
    if active != builtin:
        return []
    query = """
        SELECT
            p.category AS category,
            COUNT(DISTINCT o.order_id) AS orders,
            COUNT(DISTINCT r.order_id) AS returned,
            ROUND(
                100.0 * COUNT(DISTINCT r.order_id) / NULLIF(COUNT(DISTINCT o.order_id), 0),
                2
            ) AS return_rate
        FROM orders o
        JOIN order_items oi ON oi.order_id = o.order_id
        JOIN products p ON oi.product_id = p.product_id
        LEFT JOIN returns r ON r.order_id = o.order_id
        WHERE o.status IN ('completed', 'paid')
        GROUP BY p.category
        ORDER BY return_rate ASC, p.category
    """
    with closing(sqlite3.connect(str(active))) as conn:
        rows = pd.read_sql_query(query, conn).to_dict("records")
    return rows


def enrich_governed_order_frame(
    df: pd.DataFrame | None,
    db_path: str | Path | None = None,
) -> pd.DataFrame | None:
    """返回带 `is_valid` 的订单明细；条件不满足时原样返回。"""
    if df is None or len(df) == 0 or "order_id" not in df.columns:
        return df

    if "is_valid" in df.columns:  # 已经处理过
        return df

    try:
        active = Path(db_path or config.get_active_db_path()).resolve()
        builtin = Path(config.ECOMMERCE_DB_PATH).resolve()
        if active != builtin:
            return df
        metrics = _order_metrics(active)
    except Exception:
        return df

    if metrics.empty:
        return df

    work = df.copy()
    work["order_id"] = work["order_id"].astype(str)
    metrics["order_id"] = metrics["order_id"].astype(str)
    metrics = metrics.rename(columns={"status": "_db_status", "gmv": "_db_gmv", "profit": "_db_profit"})
    merged = work.merge(metrics, on="order_id", how="left")

    matched = merged["_db_gmv"].notna().mean()
    if matched < 0.8:
        return df

    merged["is_valid"] = merged["_db_status"].isin(["completed", "paid"])
    merged["total_amount"] = pd.to_numeric(merged["_db_gmv"], errors="coerce").fillna(0.0)
    merged["profit_margin"] = pd.to_numeric(merged["_db_profit"], errors="coerce").fillna(0.0)
    # 无效订单不参与退货率/客单价分母；保留原 returned 列，由下游按 is_valid 过滤
    merged.loc[~merged["is_valid"], ["total_amount", "profit_margin"]] = 0.0
    merged.attrs["governed_source"] = str(active)
    merged.attrs["governed_matched"] = float(matched)
    return merged

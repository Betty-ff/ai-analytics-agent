"""经营总览多维 OLAP 切片与 5 场景查询（支持 builtin / olist / wide）。"""
from __future__ import annotations

import hashlib
import sqlite3
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app import config
from app.sql_rag.sql_guard import execute_readonly_query

_OLAP_CACHE_LOCK = threading.Lock()
_OLAP_CACHE: "OrderedDict[str, tuple[float, dict[str, Any]]]" = OrderedDict()
_OLAP_CACHE_MAX = 64
_OLAP_CACHE_TTL_SECONDS = 120.0

_TIME_GRAIN_EXPR = {
    "day": "substr(o.order_date, 1, 10)",
    "week": "strftime('%Y-W%W', o.order_date)",
    "month": "substr(o.order_date, 1, 7)",
    "quarter": "substr(o.order_date, 1, 4) || '-Q' || ((CAST(substr(o.order_date, 6, 2) AS INTEGER) + 2) / 3)",
    "year": "substr(o.order_date, 1, 4)",
}


@dataclass(frozen=True)
class OverviewQueryFilter:
    date_from: str | None = None
    date_to: str | None = None
    time_grain: str = "month"
    category: str | None = None
    region: str | None = None
    channel: str | None = None
    drill_level: str = "all"
    drill_value: str | None = None


def query_overview_olap(
    db_path: str | Path,
    metrics_path: str | Path,
    artifacts_dir: str | Path,
    *,
    schema_pack: str = "builtin",
    version_hash: str = "",
    filters: OverviewQueryFilter | None = None,
) -> dict[str, Any]:
    """参数化只读 OLAP 聚合（Slice / Roll-up / Drill-down），带线程安全 TTL 缓存。"""
    f = filters or OverviewQueryFilter()
    grain = f.time_grain if f.time_grain in _TIME_GRAIN_EXPR else "month"
    cache_raw = f"{Path(db_path).resolve()}|{schema_pack}|{version_hash}|{grain}|{f.date_from}|{f.date_to}|{f.category}|{f.region}|{f.channel}|{f.drill_level}|{f.drill_value}"
    cache_key = hashlib.sha256(cache_raw.encode("utf-8")).hexdigest()

    now = time.monotonic()
    with _OLAP_CACHE_LOCK:
        hit = _OLAP_CACHE.get(cache_key)
        if hit is not None and (now - hit[0]) < _OLAP_CACHE_TTL_SECONDS:
            _OLAP_CACHE.move_to_end(cache_key)
            return dict(hit[1])

    params: list[Any] = []
    if schema_pack == "builtin":
        clauses = ["o.status IN ('completed', 'paid')"]
        if f.date_from:
            clauses.append("o.order_date >= ?")
            params.append(f.date_from)
        if f.date_to:
            clauses.append("o.order_date <= ?")
            params.append(f.date_to)
        if f.category:
            clauses.append("p.category = ?")
            params.append(f.category)
        if f.region:
            clauses.append("c.city = ?")
            params.append(f.region)
        if f.channel:
            clauses.append("o.channel = ?")
            params.append(f.channel)
        where_sql = " WHERE " + " AND ".join(clauses)
        period_expr = _TIME_GRAIN_EXPR[grain]
        sql = f"""
            SELECT
                {period_expr} AS period,
                COUNT(DISTINCT o.order_id) AS orders,
                ROUND(SUM(oi.quantity * oi.unit_price - oi.discount_amount), 2) AS gmv
            FROM orders o
            JOIN order_items oi ON oi.order_id = o.order_id
            JOIN products p ON p.product_id = oi.product_id
            JOIN customers c ON c.customer_id = o.customer_id
            {where_sql}
            GROUP BY period
            ORDER BY period ASC
        """
        drill_sql = None
        drill_params = list(params)
        if f.drill_level == "category->product" and f.category:
            drill_sql = f"""
                SELECT p.product_name AS label, ROUND(SUM(oi.quantity * oi.unit_price - oi.discount_amount), 2) AS gmv
                FROM orders o
                JOIN order_items oi ON oi.order_id = o.order_id
                JOIN products p ON p.product_id = oi.product_id
                JOIN customers c ON c.customer_id = o.customer_id
                {where_sql}
                GROUP BY p.product_name
                ORDER BY gmv DESC
                LIMIT 20
            """
        elif f.drill_level == "region->city" and f.region:
            drill_sql = f"""
                SELECT o.channel AS label, ROUND(SUM(oi.quantity * oi.unit_price - oi.discount_amount), 2) AS gmv
                FROM orders o
                JOIN order_items oi ON oi.order_id = o.order_id
                JOIN products p ON p.product_id = oi.product_id
                JOIN customers c ON c.customer_id = o.customer_id
                {where_sql}
                GROUP BY o.channel
                ORDER BY gmv DESC
            """
        conn = sqlite3.connect(f"file:{Path(db_path).resolve()}?mode=ro", uri=True)
        try:
            trend_rows = [
                {"period": r[0], "orders": int(r[1] or 0), "gmv": float(r[2] or 0.0)}
                for r in conn.execute(sql, params).fetchall()
            ]
            drill_rows = (
                [{"label": r[0], "gmv": float(r[1] or 0.0)} for r in conn.execute(drill_sql, drill_params).fetchall()]
                if drill_sql
                else []
            )
            total_gmv = round(sum(r["gmv"] for r in trend_rows), 2)
            total_orders = sum(r["orders"] for r in trend_rows)
        finally:
            conn.close()
    elif schema_pack == "olist":
        clauses = ["o.order_status = 'delivered'"]
        if f.date_from:
            clauses.append("substr(o.order_purchase_timestamp, 1, 10) >= ?")
            params.append(f.date_from)
        if f.date_to:
            clauses.append("substr(o.order_purchase_timestamp, 1, 10) <= ?")
            params.append(f.date_to)
        if f.category:
            clauses.append("COALESCE(t.product_category_name_english, p.product_category_name, 'unknown') = ?")
            params.append(f.category)
        if f.region:
            clauses.append("c.customer_state = ?")
            params.append(f.region)
        where_sql = " WHERE " + " AND ".join(clauses)
        period_expr = _TIME_GRAIN_EXPR[grain].replace("o.order_date", "o.order_purchase_timestamp")
        sql = f"""
            SELECT
                {period_expr} AS period,
                COUNT(DISTINCT o.order_id) AS orders,
                ROUND(SUM(oi.price), 2) AS gmv
            FROM olist_orders_dataset o
            JOIN olist_order_items_dataset oi ON oi.order_id = o.order_id
            JOIN olist_products_dataset p ON p.product_id = oi.product_id
            LEFT JOIN product_category_name_translation t ON t.product_category_name = p.product_category_name
            JOIN olist_customers_dataset c ON c.customer_id = o.customer_id
            {where_sql}
            GROUP BY period
            ORDER BY period ASC
        """
        drill_sql = None
        drill_params = list(params)
        if f.drill_level == "category->product" and f.category:
            drill_sql = f"""
                SELECT oi.product_id AS label, ROUND(SUM(oi.price), 2) AS gmv
                FROM olist_orders_dataset o
                JOIN olist_order_items_dataset oi ON oi.order_id = o.order_id
                JOIN olist_products_dataset p ON p.product_id = oi.product_id
                LEFT JOIN product_category_name_translation t ON t.product_category_name = p.product_category_name
                JOIN olist_customers_dataset c ON c.customer_id = o.customer_id
                {where_sql}
                GROUP BY oi.product_id
                ORDER BY gmv DESC
                LIMIT 20
            """
        conn = sqlite3.connect(f"file:{Path(db_path).resolve()}?mode=ro", uri=True)
        try:
            trend_rows = [
                {"period": r[0], "orders": int(r[1] or 0), "gmv": float(r[2] or 0.0)}
                for r in conn.execute(sql, params).fetchall()
            ]
            drill_rows = (
                [{"label": r[0], "gmv": float(r[1] or 0.0)} for r in conn.execute(drill_sql, drill_params).fetchall()]
                if drill_sql
                else []
            )
            total_gmv = round(sum(r["gmv"] for r in trend_rows), 2)
            total_orders = sum(r["orders"] for r in trend_rows)
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(f"file:{Path(db_path).resolve()}?mode=ro", uri=True)
        try:
            sales_cols = {
                str(r[1]) for r in conn.execute("PRAGMA table_info('sales')").fetchall()
            }
            clauses = ["1=1"]
            if f.date_from and "order_date" in sales_cols:
                clauses.append("order_date >= ?")
                params.append(f.date_from)
            if f.date_to and "order_date" in sales_cols:
                clauses.append("order_date <= ?")
                params.append(f.date_to)
            if f.category and "category" in sales_cols:
                clauses.append("category = ?")
                params.append(f.category)
            if f.region and "region" in sales_cols:
                clauses.append("region = ?")
                params.append(f.region)
            where_sql = " WHERE " + " AND ".join(clauses)
            period_expr = _TIME_GRAIN_EXPR[grain].replace("o.order_date", "order_date")
            if {"order_date", "total_amount"}.issubset(sales_cols):
                sql = f"""
                    SELECT {period_expr} AS period, COUNT(*) AS orders, ROUND(SUM(total_amount), 2) AS gmv
                    FROM sales
                    {where_sql}
                    GROUP BY period
                    ORDER BY period ASC
                """
                trend_rows = [
                    {"period": r[0], "orders": int(r[1] or 0), "gmv": float(r[2] or 0.0)}
                    for r in conn.execute(sql, params).fetchall()
                ]
            else:
                trend_rows = []
            drill_rows = []
            total_gmv = round(sum(r["gmv"] for r in trend_rows), 2)
            total_orders = sum(r["orders"] for r in trend_rows)
        finally:
            conn.close()

    payload = {
        "time_grain": grain,
        "total_gmv": total_gmv,
        "total_orders": total_orders,
        "avg_order_value": round(total_gmv / total_orders, 2) if total_orders else 0.0,
        "trend": trend_rows,
        "drill_rows": drill_rows,
        "filters": {
            "date_from": f.date_from,
            "date_to": f.date_to,
            "category": f.category,
            "region": f.region,
            "channel": f.channel,
            "drill_level": f.drill_level,
        },
        "cache_hit": False,
    }
    with _OLAP_CACHE_LOCK:
        _OLAP_CACHE[cache_key] = (now, payload)
        _OLAP_CACHE.move_to_end(cache_key)
        while len(_OLAP_CACHE) > _OLAP_CACHE_MAX:
            _OLAP_CACHE.popitem(last=False)
    return payload


def get_overview_filter_options(
    db_path: str | Path,
    *,
    schema_pack: str = "builtin",
) -> dict[str, Any]:
    """返回当前数据集可用的 OLAP 下拉筛选选项与日期范围。"""
    p = Path(db_path).resolve()
    if not p.exists():
        return {"channels": [], "regions": [], "categories": [], "date_from": "", "date_to": ""}
    conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    try:
        if schema_pack == "builtin":
            channels = [r[0] for r in conn.execute("SELECT DISTINCT channel FROM orders WHERE channel IS NOT NULL ORDER BY channel").fetchall()]
            regions = [r[0] for r in conn.execute("SELECT DISTINCT city FROM customers WHERE city IS NOT NULL ORDER BY city").fetchall()]
            categories = [r[0] for r in conn.execute("SELECT DISTINCT category FROM products WHERE category IS NOT NULL ORDER BY category").fetchall()]
            dmin, dmax = conn.execute("SELECT MIN(order_date), MAX(order_date) FROM orders").fetchone()
        elif schema_pack == "olist":
            channels = [r[0] for r in conn.execute("SELECT DISTINCT payment_type FROM olist_order_payments_dataset WHERE payment_type IS NOT NULL ORDER BY payment_type").fetchall()]
            regions = [r[0] for r in conn.execute("SELECT DISTINCT customer_state FROM olist_customers_dataset WHERE customer_state IS NOT NULL ORDER BY customer_state").fetchall()]
            categories = [
                r[0]
                for r in conn.execute(
                    "SELECT DISTINCT COALESCE(t.product_category_name_english, p.product_category_name, 'unknown') AS cat "
                    "FROM olist_products_dataset p "
                    "LEFT JOIN product_category_name_translation t ON t.product_category_name = p.product_category_name "
                    "ORDER BY cat"
                ).fetchall()
            ]
            dmin, dmax = conn.execute(
                "SELECT MIN(substr(order_purchase_timestamp, 1, 10)), MAX(substr(order_purchase_timestamp, 1, 10)) FROM olist_orders_dataset"
            ).fetchone()
        else:
            cols = {r[1] for r in conn.execute("PRAGMA table_info('sales')").fetchall()}
            channels = []
            regions = [r[0] for r in conn.execute("SELECT DISTINCT region FROM sales WHERE region IS NOT NULL ORDER BY region").fetchall()] if "region" in cols else []
            categories = [r[0] for r in conn.execute("SELECT DISTINCT category FROM sales WHERE category IS NOT NULL ORDER BY category").fetchall()] if "category" in cols else []
            dmin, dmax = conn.execute("SELECT MIN(order_date), MAX(order_date) FROM sales").fetchone() if "order_date" in cols else ("", "")
        return {
            "channels": channels,
            "regions": regions,
            "categories": categories,
            "date_from": str(dmin or "")[:10],
            "date_to": str(dmax or "")[:10],
        }
    finally:
        conn.close()


def query_overview_scenes(
    db_path: str | Path,
    artifacts_dir: str | Path,
    *,
    schema_pack: str = "builtin",
    filters: OverviewQueryFilter | None = None,
) -> dict[str, Any]:
    """一次查询返回 5 大场景分类视图数据（经营总览 / 渠道与城市 / 商品与类目 / 客户与RFM / 退货与服务）。"""
    import pandas as pd

    f = filters or OverviewQueryFilter()
    grain = f.time_grain if f.time_grain in _TIME_GRAIN_EXPR else "month"
    p = Path(db_path).resolve()
    if not p.exists():
        return {"error": f"数据库不存在: {p}"}

    params: list[Any] = []
    conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    try:
        if schema_pack == "builtin":
            clauses = ["o.status IN ('completed', 'paid')"]
            if f.date_from:
                clauses.append("o.order_date >= ?")
                params.append(f.date_from)
            if f.date_to:
                clauses.append("o.order_date <= ?")
                params.append(f.date_to)
            if f.category:
                clauses.append("p.category = ?")
                params.append(f.category)
            if f.region:
                clauses.append("c.city = ?")
                params.append(f.region)
            if f.channel:
                clauses.append("o.channel = ?")
                params.append(f.channel)
            where_sql = " WHERE " + " AND ".join(clauses)
            period_expr = _TIME_GRAIN_EXPR[grain]
            base_from = (
                "FROM orders o "
                "JOIN order_items oi ON oi.order_id = o.order_id "
                "JOIN products p ON p.product_id = oi.product_id "
                "JOIN customers c ON c.customer_id = o.customer_id "
                f"{where_sql}"
            )
            gmv_expr = "SUM(oi.quantity * oi.unit_price - oi.discount_amount)"

            trend = [
                [r[0], int(r[1] or 0), round(float(r[2] or 0.0), 2)]
                for r in conn.execute(
                    f"SELECT {period_expr} AS period, COUNT(DISTINCT o.order_id), {gmv_expr} {base_from} GROUP BY period ORDER BY period ASC",
                    params,
                ).fetchall()
            ]
            total_gmv = round(sum(r[2] for r in trend), 2)
            total_orders = sum(r[1] for r in trend)
            aov = round(total_gmv / total_orders, 2) if total_orders else 0.0

            by_channel = [
                [r[0], int(r[1] or 0), round(float(r[2] or 0.0), 2), round(float(r[2] or 0.0) / r[1], 2) if r[1] else 0.0,
                 round(100.0 * float(r[2] or 0.0) / total_gmv, 2) if total_gmv else 0.0]
                for r in conn.execute(
                    f"SELECT o.channel, COUNT(DISTINCT o.order_id), {gmv_expr} {base_from} GROUP BY o.channel ORDER BY 3 DESC",
                    params,
                ).fetchall()
            ]
            by_city = [
                [r[0], int(r[1] or 0), round(float(r[2] or 0.0), 2), round(float(r[2] or 0.0) / r[1], 2) if r[1] else 0.0,
                 round(100.0 * float(r[2] or 0.0) / total_gmv, 2) if total_gmv else 0.0]
                for r in conn.execute(
                    f"SELECT c.city, COUNT(DISTINCT o.order_id), {gmv_expr} {base_from} GROUP BY c.city ORDER BY 3 DESC",
                    params,
                ).fetchall()
            ]
            by_category = [
                [r[0], int(r[1] or 0), round(float(r[2] or 0.0), 2),
                 round(100.0 * float(r[2] or 0.0) / total_gmv, 2) if total_gmv else 0.0]
                for r in conn.execute(
                    f"SELECT p.category, SUM(oi.quantity), {gmv_expr} {base_from} GROUP BY p.category ORDER BY 3 DESC",
                    params,
                ).fetchall()
            ]
            drill_products = [
                [r[0], r[1], int(r[2] or 0), round(float(r[3] or 0.0), 2)]
                for r in conn.execute(
                    f"SELECT p.product_name, p.category, SUM(oi.quantity), {gmv_expr} {base_from} GROUP BY p.product_id, p.product_name, p.category ORDER BY 4 DESC LIMIT 20",
                    params,
                ).fetchall()
            ]
            by_acq_channel = [
                [r[0], int(r[1] or 0)]
                for r in conn.execute(
                    f"SELECT c.channel, COUNT(DISTINCT c.customer_id) {base_from} GROUP BY c.channel ORDER BY 2 DESC",
                    params,
                ).fetchall()
            ]
            by_cat_return = [
                [r[0], int(r[1] or 0), int(r[2] or 0),
                 round(100.0 * float(r[2] or 0) / r[1], 2) if r[1] else 0.0,
                 round(float(r[3] or 0.0), 2)]
                for r in conn.execute(
                    f"""
                    WITH ret_by_cat AS (
                        SELECT
                            p2.category AS category,
                            SUM(r2.refund_amount) AS refund_amt
                        FROM returns r2
                        JOIN orders o2 ON o2.order_id = r2.order_id
                        JOIN products p2 ON p2.product_id = r2.product_id
                        JOIN customers c2 ON c2.customer_id = o2.customer_id
                        {where_sql.replace('o.', 'o2.').replace('p.', 'p2.').replace('c.', 'c2.')}
                        GROUP BY p2.category
                    )
                    SELECT
                        p.category AS category,
                        COUNT(DISTINCT o.order_id) AS ord_cnt,
                        COUNT(DISTINCT CASE WHEN r.order_id IS NOT NULL THEN o.order_id END) AS ret_cnt,
                        COALESCE(MAX(rbc.refund_amt), 0.0) AS ref_amt
                    FROM order_items oi
                    JOIN orders o ON oi.order_id = o.order_id
                    JOIN products p ON oi.product_id = p.product_id
                    JOIN customers c ON c.customer_id = o.customer_id
                    LEFT JOIN returns r ON r.order_id = o.order_id
                    LEFT JOIN ret_by_cat rbc ON rbc.category = p.category
                    {where_sql}
                    GROUP BY p.category
                    ORDER BY (100.0 * COUNT(DISTINCT CASE WHEN r.order_id IS NOT NULL THEN o.order_id END) / NULLIF(COUNT(DISTINCT o.order_id), 0)) DESC, p.category
                    """,
                    params + params,
                ).fetchall()
            ]
            ret_clauses = ["o.status IN ('completed', 'paid')"]
            ret_params: list[Any] = []
            if f.date_from:
                ret_clauses.append("o.order_date >= ?")
                ret_params.append(f.date_from)
            if f.date_to:
                ret_clauses.append("o.order_date <= ?")
                ret_params.append(f.date_to)
            if f.category:
                ret_clauses.append("p.category = ?")
                ret_params.append(f.category)
            if f.region:
                ret_clauses.append("c.city = ?")
                ret_params.append(f.region)
            if f.channel:
                ret_clauses.append("o.channel = ?")
                ret_params.append(f.channel)
            by_return_reason = [
                [r[0], int(r[1] or 0), round(float(r[2] or 0.0), 2)]
                for r in conn.execute(
                    f"""
                    SELECT r.reason, COUNT(*), ROUND(SUM(r.refund_amount), 2)
                    FROM returns r
                    JOIN orders o ON o.order_id = r.order_id
                    JOIN products p ON p.product_id = r.product_id
                    JOIN customers c ON c.customer_id = o.customer_id
                    WHERE {' AND '.join(ret_clauses)}
                    GROUP BY r.reason
                    ORDER BY 2 DESC
                    """,
                    ret_params,
                ).fetchall()
            ]
        elif schema_pack == "olist":
            clauses = ["o.order_status = 'delivered'"]
            if f.date_from:
                clauses.append("substr(o.order_purchase_timestamp, 1, 10) >= ?")
                params.append(f.date_from)
            if f.date_to:
                clauses.append("substr(o.order_purchase_timestamp, 1, 10) <= ?")
                params.append(f.date_to)
            if f.category:
                clauses.append("COALESCE(t.product_category_name_english, p.product_category_name, 'unknown') = ?")
                params.append(f.category)
            if f.region:
                clauses.append("c.customer_state = ?")
                params.append(f.region)
            where_sql = " WHERE " + " AND ".join(clauses)
            period_expr = _TIME_GRAIN_EXPR[grain].replace("o.order_date", "o.order_purchase_timestamp")
            base_from = (
                "FROM olist_orders_dataset o "
                "JOIN olist_order_items_dataset oi ON oi.order_id = o.order_id "
                "JOIN olist_products_dataset p ON p.product_id = oi.product_id "
                "LEFT JOIN product_category_name_translation t ON t.product_category_name = p.product_category_name "
                "JOIN olist_customers_dataset c ON c.customer_id = o.customer_id "
                f"{where_sql}"
            )
            trend = [
                [r[0], int(r[1] or 0), round(float(r[2] or 0.0), 2)]
                for r in conn.execute(
                    f"SELECT {period_expr} AS period, COUNT(DISTINCT o.order_id), SUM(oi.price) {base_from} GROUP BY period ORDER BY period ASC",
                    params,
                ).fetchall()
            ]
            total_gmv = round(sum(r[2] for r in trend), 2)
            total_orders = sum(r[1] for r in trend)
            aov = round(total_gmv / total_orders, 2) if total_orders else 0.0
            # 支付方式汇总通过按 order_id 预聚合避免与 order_items 笛卡尔积扇出
            by_channel = [
                [r[0], int(r[1] or 0), round(float(r[2] or 0.0), 2), round(float(r[2] or 0.0) / r[1], 2) if r[1] else 0.0,
                 round(100.0 * float(r[2] or 0.0) / total_gmv, 2) if total_gmv else 0.0]
                for r in conn.execute(
                    f"""
                    WITH filtered_orders AS (
                        SELECT DISTINCT o.order_id {base_from}
                    )
                    SELECT op.payment_type, COUNT(DISTINCT op.order_id), SUM(op.payment_value)
                    FROM olist_order_payments_dataset op
                    JOIN filtered_orders fo ON fo.order_id = op.order_id
                    GROUP BY op.payment_type
                    ORDER BY 3 DESC
                    """,
                    params,
                ).fetchall()
            ]
            by_city = [
                [r[0], int(r[1] or 0), round(float(r[2] or 0.0), 2), round(float(r[2] or 0.0) / r[1], 2) if r[1] else 0.0,
                 round(100.0 * float(r[2] or 0.0) / total_gmv, 2) if total_gmv else 0.0]
                for r in conn.execute(
                    f"SELECT c.customer_state, COUNT(DISTINCT o.order_id), SUM(oi.price) {base_from} GROUP BY c.customer_state ORDER BY 3 DESC LIMIT 20",
                    params,
                ).fetchall()
            ]
            by_category = [
                [r[0], int(r[1] or 0), round(float(r[2] or 0.0), 2),
                 round(100.0 * float(r[2] or 0.0) / total_gmv, 2) if total_gmv else 0.0]
                for r in conn.execute(
                    f"SELECT COALESCE(t.product_category_name_english, p.product_category_name, 'unknown') AS cat, COUNT(oi.order_item_id), SUM(oi.price) {base_from} GROUP BY cat ORDER BY 3 DESC LIMIT 20",
                    params,
                ).fetchall()
            ]
            drill_products = [
                [r[0], int(r[1] or 0), round(float(r[2] or 0.0), 2)]
                for r in conn.execute(
                    f"SELECT oi.product_id, COUNT(oi.order_item_id), SUM(oi.price) {base_from} GROUP BY oi.product_id ORDER BY 3 DESC LIMIT 15",
                    params,
                ).fetchall()
            ]
            by_acq_channel = []
            by_cat_return = []
            by_return_reason = [
                [f"{int(r[0])}星评价", int(r[1] or 0), 0.0]
                for r in conn.execute(
                    f"""
                    WITH filtered_orders AS (
                        SELECT DISTINCT o.order_id {base_from}
                    )
                    SELECT rev.review_score, COUNT(DISTINCT rev.review_id)
                    FROM olist_order_reviews_dataset rev
                    JOIN filtered_orders fo ON fo.order_id = rev.order_id
                    GROUP BY rev.review_score
                    ORDER BY rev.review_score ASC
                    """,
                    params,
                ).fetchall()
            ]
        else:
            sales_cols = {
                str(r[1]) for r in conn.execute("PRAGMA table_info('sales')").fetchall()
            }
            clauses = ["1=1"]
            if f.date_from and "order_date" in sales_cols:
                clauses.append("order_date >= ?")
                params.append(f.date_from)
            if f.date_to and "order_date" in sales_cols:
                clauses.append("order_date <= ?")
                params.append(f.date_to)
            if f.category and "category" in sales_cols:
                clauses.append("category = ?")
                params.append(f.category)
            if f.region and "region" in sales_cols:
                clauses.append("region = ?")
                params.append(f.region)
            where_sql = " WHERE " + " AND ".join(clauses)
            period_expr = _TIME_GRAIN_EXPR[grain].replace("o.order_date", "order_date")
            if {"order_date", "total_amount"}.issubset(sales_cols):
                trend = [
                    [r[0], int(r[1] or 0), round(float(r[2] or 0.0), 2)]
                    for r in conn.execute(
                        f"SELECT {period_expr} AS period, COUNT(*), SUM(total_amount) FROM sales {where_sql} GROUP BY period ORDER BY period ASC",
                        params,
                    ).fetchall()
                ]
            else:
                trend = []
            total_gmv = round(sum(r[2] for r in trend), 2)
            total_orders = sum(r[1] for r in trend)
            aov = round(total_gmv / total_orders, 2) if total_orders else 0.0
            by_channel = []
            if {"region", "total_amount"}.issubset(sales_cols):
                by_city = [
                    [r[0], int(r[1] or 0), round(float(r[2] or 0.0), 2), round(float(r[2] or 0.0) / r[1], 2) if r[1] else 0.0,
                     round(100.0 * float(r[2] or 0.0) / total_gmv, 2) if total_gmv else 0.0]
                    for r in conn.execute(
                        f"SELECT region, COUNT(*), SUM(total_amount) FROM sales {where_sql} GROUP BY region ORDER BY 3 DESC",
                        params,
                    ).fetchall()
                ]
            else:
                by_city = []
            if {"category", "total_amount"}.issubset(sales_cols):
                by_category = [
                    [r[0], int(r[1] or 0), round(float(r[2] or 0.0), 2),
                     round(100.0 * float(r[2] or 0.0) / total_gmv, 2) if total_gmv else 0.0]
                    for r in conn.execute(
                        f"SELECT category, COUNT(*), SUM(total_amount) FROM sales {where_sql} GROUP BY category ORDER BY 3 DESC",
                        params,
                    ).fetchall()
                ]
            else:
                by_category = []
            drill_products = []
            by_acq_channel = []
            by_cat_return = []
            by_return_reason = []
    finally:
        conn.close()

    # RFM 分群汇总（大小写无关匹配 Segment / Monetary，兼容大小写列名）
    by_rfm: list[list[Any]] = []
    rfm_path = Path(artifacts_dir) / "customer_segments.csv"
    if rfm_path.exists():
        try:
            rfm_df = pd.read_csv(rfm_path)
            col_lower_map = {str(c).strip().lower(): c for c in rfm_df.columns}
            seg_col = next(
                (col_lower_map[k] for k in ("segment", "cluster_label", "客户分群", "label", "cluster") if k in col_lower_map),
                None,
            )
            m_col = next(
                (col_lower_map[k] for k in ("monetary", "m", "total_spent", "amount") if k in col_lower_map),
                None,
            )
            if seg_col:
                total_c = max(len(rfm_df), 1)
                for seg, grp in rfm_df.groupby(seg_col):
                    avg_m = round(float(pd.to_numeric(grp[m_col], errors="coerce").mean()), 2) if m_col else 0.0
                    by_rfm.append([str(seg), int(len(grp)), round(100.0 * len(grp) / total_c, 2), avg_m])
                by_rfm.sort(key=lambda x: x[1], reverse=True)
        except Exception:
            pass

    return {
        "time_grain": grain,
        "summary": {
            "total_gmv": total_gmv,
            "total_orders": total_orders,
            "aov": aov,
        },
        "trend": trend,
        "by_channel": by_channel,
        "by_city": by_city,
        "by_category": by_category,
        "drill_products": drill_products,
        "by_rfm": by_rfm,
        "by_acq_channel": by_acq_channel,
        "by_cat_return": by_cat_return,
        "by_return_reason": by_return_reason,
    }

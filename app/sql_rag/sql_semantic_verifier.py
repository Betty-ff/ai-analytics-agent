"""L3 语义验证器（Phase 2 M2.2）— 拦截只读语法护栏无法发现的语义静默错误。

检测项：
1. JOIN 扇出重复聚合：order_items / olist_order_items / olist_order_payments 直接连 orders
   后未先去重/子查询聚合就 SUM(coupon_amount / shipping_fee / payment_value)。
2. 未去重计数：多表 JOIN 下使用 COUNT(*) 或未加 DISTINCT 的 COUNT(order_id / customer_id)。
3. 除零风险：比率除法表达式缺少 NULLIF(..., 0) 保护。
4. 执行后 0 行 / 全 NULL 枚举失配诊断：提取 WHERE 等值字面量并提示库内真实枚举样例。
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

_FANOUT_FIELDS = ("coupon_amount", "shipping_fee", "payment_value", "price", "freight_value")
_FANOUT_TABLES = (
    "order_items",
    "olist_orders_dataset",
    "olist_order_items",
    "olist_order_items_dataset",
    "olist_order_payments",
    "olist_order_payments_dataset",
    "olist_order_reviews_dataset",
    "returns",
)
_JOIN_RE = re.compile(r"\bJOIN\b", re.IGNORECASE)
_SUM_RE = re.compile(r"\bSUM\s*\(\s*(?:[a-zA-Z_][\w]*\.)?(" + "|".join(_FANOUT_FIELDS) + r")\s*\)", re.IGNORECASE)
_COUNT_STAR_RE = re.compile(r"\bCOUNT\s*\(\s*\*\s*\)", re.IGNORECASE)
_COUNT_ID_RE = re.compile(r"\bCOUNT\s*\(\s*(?!DISTINCT\b)(?:[a-zA-Z_][\w]*\.)?(order_id|customer_id)\s*\)", re.IGNORECASE)
_DIV_NO_NULLIF_RE = re.compile(r"/\s*(?!NULLIF\b)(?:COUNT|SUM)\s*\(", re.IGNORECASE)
_WHERE_EQ_RE = re.compile(
    r"(?:[a-zA-Z_][\w]*\.)?([a-zA-Z_][\w]*)\s*=\s*'([^']{1,64})'",
    re.IGNORECASE,
)


def verify_sql_semantics(sql: str, *, schema_pack: str = "builtin") -> list[dict[str, str]]:
    """静态检查 SQL 语义风险，返回告警列表 [{code, severity, message, hint}]。"""
    warnings: list[dict[str, str]] = []
    if not sql or not sql.strip():
        return warnings

    sql_upper = sql.upper()
    has_join = bool(_JOIN_RE.search(sql))
    has_cte_or_subquery = bool(re.search(r"\bWITH\b|\(\s*SELECT\b", sql, re.IGNORECASE))

    # 1. JOIN 扇出重复聚合检测
    if has_join and any(t.upper() in sql_upper for t in _FANOUT_TABLES):
        has_olist_dual_1n = (
            ("OLIST_ORDER_ITEMS" in sql_upper)
            and ("OLIST_ORDER_PAYMENTS" in sql_upper or "OLIST_ORDER_REVIEWS" in sql_upper)
        )
        for m in _SUM_RE.finditer(sql):
            field = m.group(1).lower()
            # 对于 price / freight_value：仅在 Olist 多对多（items × payments / reviews）未预聚合时报警
            if field in ("price", "freight_value") and not has_olist_dual_1n:
                continue
            if not has_cte_or_subquery:
                warnings.append(
                    {
                        "code": "JOIN_FANOUT_SUM",
                        "severity": "high",
                        "message": f"多表连接后直接 SUM({field}) 可能导致订单级/支付级金额被扇出重复累加。",
                        "hint": f"请先按 order_id 在 CTE 或子查询中将明细表聚合为一行一单，再连接计算 SUM({field})。",
                    }
                )

    # 2. 多表连接未去重计数
    if has_join:
        if _COUNT_STAR_RE.search(sql):
            warnings.append(
                {
                    "code": "NON_DISTINCT_COUNT_STAR",
                    "severity": "medium",
                    "message": "多表 JOIN 中使用 COUNT(*) 统计的是明细行数而非去重订单数/客户数。",
                    "hint": "若需统计订单数或客户数，请改用 COUNT(DISTINCT order_id) 或 COUNT(DISTINCT customer_id)。",
                }
            )
        for m in _COUNT_ID_RE.finditer(sql):
            col = m.group(1).lower()
            warnings.append(
                {
                    "code": "NON_DISTINCT_COUNT_ID",
                    "severity": "high",
                    "message": f"多表 JOIN 中使用 COUNT({col}) 未加 DISTINCT，可能导致计数虚高。",
                    "hint": f"请改为 COUNT(DISTINCT {col})。",
                }
            )

    # 3. 比率除零风险
    if _DIV_NO_NULLIF_RE.search(sql):
        warnings.append(
            {
                "code": "UNSAFE_DIVISION",
                "severity": "low",
                "message": "比率除法分母未使用 NULLIF(..., 0) 保护，分母为 0 时可能返回异常或 NULL。",
                "hint": "请将分母包裹为 NULLIF(分母表达式, 0)。",
            }
        )

    return warnings


def diagnose_query_result(
    sql: str,
    rows: list[Any],
    db_path: str | Path | None = None,
) -> list[str]:
    """执行后结果诊断：返回 0 行或全 NULL 时核对 WHERE 字面量是否枚举值失配。"""
    notes: list[str] = []
    if not rows:
        notes.append("查询返回 0 行：请检查过滤条件时间范围或枚举值是否与库内取值一致。")
    elif all(
        all(v is None for v in (r.values() if isinstance(r, dict) else r))
        for r in rows
    ):
        notes.append("查询结果全部为 NULL：可能未命中有效订单或过滤条件过严。")
    else:
        return notes

    if not db_path:
        return notes

    db_file = Path(db_path)
    if not db_file.exists():
        return notes

    eq_pairs = _WHERE_EQ_RE.findall(sql or "")
    if not eq_pairs:
        return notes

    conn = sqlite3.connect(f"file:{db_file.resolve()}?mode=ro", uri=True)
    try:
        tables = [
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        ]
        for col, lit in eq_pairs[:3]:
            for tbl in tables:
                cols = {r[1].lower() for r in conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()}
                if col.lower() not in cols:
                    continue
                sample = [
                    str(r[0])
                    for r in conn.execute(
                        f'SELECT DISTINCT "{col}" FROM "{tbl}" WHERE "{col}" IS NOT NULL LIMIT 8'
                    ).fetchall()
                ]
                if sample and lit not in sample:
                    notes.append(
                        f"字段 {tbl}.{col} 的库内实际枚举值样例为 {sample}，与过滤值 '{lit}' 不一致（可能存在中英文/大小写差异）。"
                    )
                break
    except Exception:
        pass
    finally:
        conn.close()
    return notes

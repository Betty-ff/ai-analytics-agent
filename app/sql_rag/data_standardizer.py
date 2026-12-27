"""电商数据标准化：把任意电商 CSV 映射成标准宽表，供受控指标问数。

设计背景（需求 A「换一批电商数据继续问数」）：
    受控指标（metrics）的 SQL 是针对固定 Schema 写的，要支持「换数据」，
    就必须先加一层「数据标准化」——把五花八门的电商 CSV 列名，通过
    :func:`auto_pipeline.detect_columns` 识别后，重命名成一套标准字段，
    再落成一张标准宽表 SQLite。这样受控指标只需基于标准字段写 SQL，
    「换数据」只换数据、不换口径。

标准宽表（表名 ``sales``，一行 = 一条销售/订单明细记录）：
    - order_id     订单号
    - order_date   下单日期（ISO 字符串，如 2024-01-15）
    - customer_id  客户号
    - product_id   商品号（可选）
    - category     品类（可选）
    - quantity     数量
    - total_amount 订单金额
    - returned     退货标识（0/1）
    - region       地区（可选）
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pandas as pd

from app.analytics.auto_pipeline import detect_columns

# 标准宽表的核心字段（问数必需）。这些 role 均已在 auto_pipeline.COLUMN_PATTERNS
# 里定义了别名，detect_columns 可直接识别。
STANDARD_ROLES = [
    "order_id",
    "order_date",
    "customer_id",
    "product_id",
    "category",
    "quantity",
    "total_amount",
    "returned",
    "region",
]

# 数值型标准字段（标准化时强制转数值，无法转换的置 0）
_NUMERIC_ROLES = {"quantity", "total_amount"}

# 退货标识：标准化时统一成 0/1
_RETURN_ROLE = "returned"


def standardize_dataframe(
    df: pd.DataFrame,
    column_map: dict[str, str] | None = None,
) -> tuple[pd.DataFrame, dict[str, str]]:
    """把原始 DataFrame 标准化成标准宽表。

    Args:
        df: 原始 DataFrame。
        column_map: detect_columns 的结果；缺省时自动识别。

    Returns:
        (标准化的 DataFrame, {标准字段: 原始列名})。标准化的 DataFrame
        只保留识别出的标准字段，并完成类型规整（日期→ISO 字符串、数值→
        float、退货→0/1）。
    """
    mapping = column_map if column_map is not None else detect_columns(df)

    # 只保留识别到的标准字段，并重命名
    rename = {}
    for role in STANDARD_ROLES:
        col = mapping.get(role)
        if col and col in df.columns:
            rename[col] = role

    out = df[list(rename.keys())].rename(columns=rename).copy()

    # 类型规整
    if "order_date" in out.columns:
        out["order_date"] = pd.to_datetime(
            out["order_date"], errors="coerce"
        ).dt.strftime("%Y-%m-%d")
        out = out[out["order_date"].notna()]

    for role in _NUMERIC_ROLES:
        if role in out.columns:
            out[role] = pd.to_numeric(out[role], errors="coerce").fillna(0.0)

    if _RETURN_ROLE in out.columns:
        out[_RETURN_ROLE] = _to_return_flag(out[_RETURN_ROLE])

    return out, {role: col for col, role in rename.items()}


def _to_return_flag(series: pd.Series) -> pd.Series:
    """把退货标识统一成 0/1。"""
    def _map(v: Any) -> int:
        if isinstance(v, bool):
            return int(v)
        if isinstance(v, (int, float)):
            return int(v > 0)
        s = str(v).strip().lower()
        if s in ("1", "true", "yes", "y", "是", "退货", "已退", "returned", "return"):
            return 1
        return 0

    return series.apply(_map)


def build_wide_db(
    df: pd.DataFrame,
    db_path: str | Path,
    *,
    column_map: dict[str, str] | None = None,
    table_name: str = "sales",
) -> str:
    """把原始 DataFrame 标准化后写入 SQLite，返回数据库路径。

    写入前先删旧表（幂等：重复执行不会残留旧数据）。返回标准化后的行数
    可通过 ``df.shape`` 自行获取；此处只负责落库。
    """
    std_df, _ = standardize_dataframe(df, column_map)
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(f"DROP TABLE IF EXISTS {table_name}")
        std_df.to_sql(table_name, conn, index=False, if_exists="replace")
        conn.commit()
    finally:
        conn.close()
    return str(db_path)


def activate_wide_data_source(
    df: pd.DataFrame,
    db_path: str | Path | None = None,
    *,
    column_map: dict[str, str] | None = None,
) -> tuple[pd.DataFrame, dict[str, str]]:
    """标准化 df → 建宽表 SQLite → 切换到宽表数据源。

    一次完成「换数据」三步：标准化列名、落成宽表 SQLite、把问数数据源切到
    宽表（含宽表版受控指标）。返回 (标准化 DataFrame, {标准字段: 原始列名})。
    """
    from app.config import WIDE_DB_PATH, WIDE_METRICS_PATH, set_wide_data_source

    target = Path(db_path) if db_path else Path(WIDE_DB_PATH)
    std_df, mapping = standardize_dataframe(df, column_map)
    build_wide_db(std_df, target)
    set_wide_data_source(str(target), WIDE_METRICS_PATH)
    return std_df, mapping

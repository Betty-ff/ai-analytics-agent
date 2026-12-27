"""数据自动清洗与特征预处理。"""
from __future__ import annotations

import os
import warnings

import numpy as np
import pandas as pd

from app.analytics.pipeline.patterns import normalize_return_series

warnings.filterwarnings("ignore")

def auto_preprocess(df: pd.DataFrame, column_map: dict) -> pd.DataFrame:
    """
    自动预处理管道

    Args:
        df: 原始 DataFrame
        column_map: detect_columns 返回的列名映射

    Returns:
        清洗后的 DataFrame
    """
    df = df.copy()

    # 1. 解析日期列
    date_col = column_map.get("order_date")
    if date_col and date_col in df.columns:
        df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
        # 保存一份干净的日期列
        df["_order_date_parsed"] = df[date_col]

    # 2. 处理退货列（Yes/No、是否 → 1/0）
    #    注意：pandas 3 的字符串列 dtype 是 str 而不是 object，
    #    所以这里不能再用 dtype == "object" 判断，否则整段被跳过，
    #    后面 astype(int) 就会因为 "No"/"Yes" 直接抛错、退货模型训练失败。
    return_col = column_map.get("returned")
    if return_col and return_col in df.columns:
        df[return_col] = normalize_return_series(df[return_col])

    # 3. 填充缺失值（注意：这一步在计算利润之前执行，
    #    后面新算出来的 NaN 不会被这里填充，会原样保留 —— 这正是我们要的）
    for col in df.columns:
        if df[col].dtype in ("int64", "float64", "int32", "float32"):
            df[col] = df[col].fillna(df[col].median() if df[col].notna().any() else 0)
        else:
            df[col] = df[col].fillna("Unknown")

    # 4. 计算衍生特征（利润）
    #    三种来源，可信度从高到低：provided(数据自带) > computed(算得出来) > unavailable(算不出)
    #    算不出来就留 NaN，绝不用「20% 利润率」这种拍脑袋的假设填数
    amount_col = column_map.get("total_amount")
    cost_col = column_map.get("cost_price")
    ship_col = column_map.get("shipping_fee")
    qty_col = column_map.get("quantity")
    profit_col = column_map.get("profit_margin")

    if profit_col and profit_col in df.columns:
        # ① 数据本身就带利润列 —— 最可信，直接沿用
        df["profit_margin"] = pd.to_numeric(df[profit_col], errors="coerce")
        df.attrs["profit_source"] = "provided"

    elif amount_col in df.columns and cost_col in df.columns:
        # ② 有收入也有成本 → 真算。注意 cost_price 是「单位成本」，要乘数量
        total_cost = pd.to_numeric(df[cost_col], errors="coerce").fillna(0)
        if qty_col in df.columns:
            total_cost = total_cost * pd.to_numeric(df[qty_col], errors="coerce").fillna(1)
        df["profit_margin"] = pd.to_numeric(df[amount_col], errors="coerce") - total_cost
        if ship_col in df.columns:
            df["profit_margin"] = df["profit_margin"] - pd.to_numeric(df[ship_col], errors="coerce").fillna(0)
        df.attrs["profit_source"] = "computed"

    else:
        # ③ 没有成本列 —— 不编造，标记为不可用
        df["profit_margin"] = np.nan
        df.attrs["profit_source"] = "unavailable"

    if "total_amount" not in df.columns and amount_col in df.columns:
        df["total_amount"] = df[amount_col]

    return df


def profit_is_available(df: pd.DataFrame) -> bool:
    """
    判断这份数据的利润列是否可以拿来讲业务结论。

    返回 False 的两种情况：
      - 原始 CSV 里既没有利润列、也没有成本列（利润无法推算）
      - 利润列整列都是空值

    下游面板/报告一律先过这个函数，避免把 NaN 当成 0 报出去。
    """
    if df is None or "profit_margin" not in df.columns:
        return False
    if df.attrs.get("profit_source") == "unavailable":
        return False
    return bool(pd.to_numeric(df["profit_margin"], errors="coerce").notna().any())

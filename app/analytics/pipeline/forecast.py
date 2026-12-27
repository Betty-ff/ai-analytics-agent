"""时序 GMV 预测基线。"""
from __future__ import annotations

import numpy as np
import pandas as pd

def forecast_gmv_series(
    df: pd.DataFrame,
    column_map: dict,
    *,
    freq: str = "W",
    horizon: int = 4,
) -> dict:
    """无外部 statsmodels 依赖的 GMV 时间序列趋势预测（仅需 order_date + total_amount）。"""
    date_col = column_map.get("order_date")
    amount_col = column_map.get("total_amount")
    if not date_col or not amount_col or date_col not in df.columns or amount_col not in df.columns:
        return {"skipped": True, "reason": "缺少下单日期或销售金额列，无法执行时序预测", "forecast": []}

    work = df[[date_col, amount_col]].copy()
    work["_dt"] = pd.to_datetime(work[date_col], errors="coerce")
    work["_amt"] = pd.to_numeric(work[amount_col], errors="coerce").fillna(0.0)
    work = work.dropna(subset=["_dt"])
    if work.empty:
        return {"skipped": True, "reason": "无有效日期记录，无法执行时序预测", "forecast": []}

    rule = "D" if freq.upper().startswith("D") else ("ME" if freq.upper().startswith("M") else "W")
    series = work.set_index("_dt")["_amt"].resample(rule).sum().astype(float)
    if len(series) < 2:
        return {"skipped": True, "reason": f"时间序列周期数不足（{len(series)} 期）", "forecast": []}

    y = series.to_numpy(dtype=float)
    x = np.arange(len(y), dtype=float)
    if len(y) >= 6:
        slope, intercept = np.polyfit(x, y, 1)
        fitted = slope * x + intercept
        resid_std = float(np.std(y - fitted))
        # 与最近 3 期均值加权平滑，避免极端外推
        last_ma = float(np.mean(y[-3:]))
        preds = []
        for step in range(1, int(horizon) + 1):
            trend_val = slope * (len(y) - 1 + step) + intercept
            val = max(0.0, 0.5 * trend_val + 0.5 * last_ma)
            preds.append(val)
        method = "linear_trend_ma_blend"
    else:
        avg = float(np.mean(y))
        resid_std = float(np.std(y))
        preds = [max(0.0, avg) for _ in range(int(horizon))]
        method = "rolling_mean_fallback"

    last_idx = series.index[-1]
    future_idx = pd.date_range(last_idx, periods=int(horizon) + 1, freq=rule)[1:]
    forecast_rows = [
        {
            "period": dt_val.strftime("%Y-%m-%d"),
            "predicted_gmv": round(val, 2),
            "lower": round(max(0.0, val - 1.96 * resid_std), 2),
            "upper": round(val + 1.96 * resid_std, 2),
        }
        for dt_val, val in zip(future_idx, preds)
    ]
    return {
        "skipped": False,
        "method": method,
        "freq": rule,
        "history_periods": int(len(series)),
        "forecast": forecast_rows,
    }

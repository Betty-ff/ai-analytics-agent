# -*- coding: utf-8 -*-
"""
Step 5 边界测试：喂各种「不友好」的数据，看管道会不会崩
每个用例都应该是「要么正常出结果，要么给出清晰的错误提示」，而不是抛异常。
"""
import sys, os, io, contextlib, tempfile
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from analytics.auto_pipeline import (detect_columns, auto_preprocess, compute_rfm,
                           run_full_pipeline, pipeline_summary, profit_is_available)

TMP = os.path.join(tempfile.gettempdir(), "wb_edge")
os.makedirs(TMP, exist_ok=True)

CASES = {}

# 1. 只有两行的极小数据
CASES["极小数据(2行)"] = pd.DataFrame({
    "order_id": ["A1", "A2"], "customer_id": ["C1", "C2"],
    "total_amount": [100.0, 200.0], "order_date": ["2024-01-01", "2024-02-01"],
    "returned": ["No", "Yes"], "category": ["X", "Y"],
})

# 2. 没有 customer_id（无法做 RFM）
CASES["缺客户ID列"] = pd.DataFrame({
    "order_id": [f"A{i}" for i in range(50)],
    "total_amount": [float(i) for i in range(50)],
    "order_date": pd.date_range("2024-01-01", periods=50).astype(str),
    "returned": ["No"] * 45 + ["Yes"] * 5,
    "category": ["X", "Y", "Z"] * 16 + ["X", "Y"],
})

# 3. 没有 total_amount
CASES["缺销售金额列"] = pd.DataFrame({
    "order_id": [f"A{i}" for i in range(50)],
    "customer_id": [f"C{i%10}" for i in range(50)],
    "order_date": pd.date_range("2024-01-01", periods=50).astype(str),
    "quantity": [1, 2, 3] * 16 + [1, 2],
})

# 4. 全是缺失值
d = pd.DataFrame({
    "order_id": [f"A{i}" for i in range(40)],
    "customer_id": [f"C{i%8}" for i in range(40)],
    "total_amount": [float(i) for i in range(40)],
    "order_date": pd.date_range("2024-01-01", periods=40).astype(str),
    "quantity": [None] * 40,
    "returned": ["No"] * 36 + ["Yes"] * 4,
})
CASES["数量列全空"] = d

# 5. 退货列只有单一取值
CASES["退货列单一值"] = pd.DataFrame({
    "order_id": [f"A{i}" for i in range(40)],
    "customer_id": [f"C{i%6}" for i in range(40)],
    "total_amount": [float(i * 3) for i in range(40)],
    "order_date": pd.date_range("2024-01-01", periods=40).astype(str),
    "returned": ["No"] * 40,
})

# 6. 中文列名
CASES["中文列名"] = pd.DataFrame({
    "订单号": [f"A{i}" for i in range(40)],
    "客户id": [f"C{i%6}" for i in range(40)],
    "销售金额": [float(i * 5) for i in range(40)],
    "下单时间": pd.date_range("2024-01-01", periods=40).astype(str),
    "是否退货": ["否"] * 36 + ["是"] * 4,
    "品类": ["服饰", "数码"] * 20,
})

# 7. 带空格和大写的英文列名
CASES["空格+大写列名"] = pd.DataFrame({
    "Order ID": [f"A{i}" for i in range(40)],
    "Customer ID": [f"C{i%6}" for i in range(40)],
    "Total Amount": [float(i * 7) for i in range(40)],
    "Order Date": pd.date_range("2024-01-01", periods=40).astype(str),
    "Returned": ["No"] * 36 + ["Yes"] * 4,
})


def probe(name, df):
    path = os.path.join(TMP, f"{name}.csv")
    df.to_csv(path, index=False, encoding="utf-8")
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            r = run_full_pipeline(path, output_dir=os.path.join(TMP, name),
                                  time_budget=3)
        s = pipeline_summary(r)
        reg = r["models"].get("regression", {})
        cls = r["models"].get("classification", {})
        reg_s = "跳过" if "regression" not in r["models"] else (
            "失败" if "error" in reg else f"R²={reg.get('r2',0):.3f}")
        cls_s = "跳过" if "classification" not in r["models"] else (
            "失败" if "error" in cls else f"AUC={cls.get('auc',0):.3f}")
        return f"OK   | 识别 {sum(1 for v in r['column_map'].values() if v):2d} 列 | RFM {r['rfm_rows']:3d} 人 | 回归 {reg_s:12s} | 分类 {cls_s}"
    except Exception as e:
        return f"CRASH| {type(e).__name__}: {e}"


def main():
    print("=" * 92)
    print("边界测试：每个用例都不允许抛异常")
    print("=" * 92)
    crashes = 0
    for name, df in CASES.items():
        line = probe(name, df)
        if line.startswith("CRASH"):
            crashes += 1
        print(f"  {line}   [{name}]")
    print("=" * 92)
    print(f"崩溃用例: {crashes} / {len(CASES)}")
    if crashes == 0:
        print("✅ 全部边界用例均未崩溃（正常出结果或给出清晰错误）")
    return crashes


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
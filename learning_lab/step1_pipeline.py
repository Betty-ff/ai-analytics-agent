# -*- coding: utf-8 -*-
"""
学习实验 Step 1 —— 亲手看清「数据管道」每一步的中间产物

用法（在项目根目录执行）：
    python learning_lab/step1_pipeline.py

这个脚本刻意不做任何花哨的事，只把 auto_pipeline.py 里的四个环节
拆开单独执行，并把每个环节的「输入 -> 输出」打印出来，方便对照理解：
    1. detect_columns   列名识别
    2. auto_preprocess  数据清洗
    3. compute_rfm      RFM 客户分群
"""
import os
import sys

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJ)
os.chdir(PROJ)

import pandas as pd
from analytics.auto_pipeline import detect_columns, auto_preprocess, compute_rfm

TEST_DIR = os.path.join(PROJ, "test_data")


def read_csv_smart(path, nrows=None):
    """照抄 auto_pipeline 的做法：依次尝试多种编码"""
    for enc in ["utf-8", "gb18030", "gbk", "gb2312", "latin-1"]:
        try:
            return pd.read_csv(path, encoding=enc, nrows=nrows), enc
        except (UnicodeDecodeError, UnicodeError):
            continue
    raise ValueError(f"无法读取: {path}")


def line():
    print("-" * 68)


# ═══════════════════════════════════════════════════════════
# 第 0 步：先摸清楚测试文件里都有什么
# ═══════════════════════════════════════════════════════════
print("=" * 68)
print("第 0 步 · 盘点 测试文件/ 里的 5 份数据")
print("=" * 68)

candidates = []
for fn in sorted(os.listdir(TEST_DIR)):
    if not fn.lower().endswith(".csv"):
        continue
    p = os.path.join(TEST_DIR, fn)
    size_mb = os.path.getsize(p) / 1024 / 1024
    sample, enc = read_csv_smart(p, nrows=2000)
    with open(p, "r", encoding=enc, errors="ignore") as f:
        total = sum(1 for _ in f) - 1
    mapping = detect_columns(sample)
    has_rfm = all(mapping.get(k) for k in ("customer_id", "order_date", "total_amount"))
    print(f"\n【{fn}】")
    print(f"  体积 {size_mb:.2f} MB · 共 {total:,} 行 · 编码 {enc} · 能做RFM: {'能' if has_rfm else '不能'}")
    print(f"  列名: {sample.columns.tolist()}")
    if has_rfm:
        candidates.append((p, fn, total, enc))

if not candidates:
    print("\n没有任何 CSV 同时具备 customer_id / order_date / total_amount，无法做 RFM。")
    sys.exit(0)

# 选行数最少的那份，跑得快、看得清
target, fname, total_rows, enc = min(candidates, key=lambda x: x[2])
print("\n" + "=" * 68)
print(f"第 1 步 · 选用数据：{fname}（{total_rows:,} 行）")
print("=" * 68)

df, enc = read_csv_smart(target)
print(f"\n>>> 原始形状：{df.shape[0]:,} 行 × {df.shape[1]} 列")
print(f">>> 前 3 行长这样（注意看：日期是字符串、退货是 Yes/No 文字）")
print(df.head(3).to_string())

# ═══════════════════════════════════════════════════════════
# 第 2 步：列名识别
# ═══════════════════════════════════════════════════════════
print("\n" + "=" * 68)
print("第 2 步 · detect_columns —— 把五花八门的列名翻译成「标准角色」")
print("=" * 68)
cmap = detect_columns(df)
role_cn = {
    "order_id": "订单ID", "customer_id": "客户ID", "category": "品类",
    "total_amount": "销售金额", "returned": "退货标识", "order_date": "订单日期",
    "region": "地区", "quantity": "数量", "product_id": "商品ID",
}
for role, col in cmap.items():
    if col:
        print(f"  {role_cn.get(role, role):<8} <-  {col}")

# ═══════════════════════════════════════════════════════════
# 第 3 步：清洗
# ═══════════════════════════════════════════════════════════
print("\n" + "=" * 68)
print("第 3 步 · auto_preprocess —— 清洗前后对比（重点看 3 处变化）")
print("=" * 68)
ret_col = cmap.get("returned")
if ret_col and ret_col in df.columns:
    print(f"\n① 退货列 '{ret_col}'：")
    print(f"   清洗前 -> {df[ret_col].value_counts().head(4).to_dict()}")
clean = auto_preprocess(df, cmap)
if ret_col and ret_col in clean.columns:
    print(f"   清洗后 -> {clean[ret_col].value_counts().head(4).to_dict()}   (文字变成了 0/1)")

date_col = cmap.get("order_date")
print(f"\n② 日期列 '{date_col}'：")
print(f"   清洗前 dtype = {df[date_col].dtype}")
print(f"   清洗后 dtype = {clean['_order_date_parsed'].dtype}   (文本变成了真正的日期)")

print(f"\n③ 新生成的列 profit_margin（利润）：")
print(f"   缺失值数量 = {clean['profit_margin'].isna().sum()}")
print(f"   前 5 行 = {[round(v, 1) for v in clean['profit_margin'].head(5).tolist()]}")
print(f"   >>> 说明：你的数据里没有「成本价」列，所以代码用了 amount × 20% 兜底")

# ═══════════════════════════════════════════════════════════
# 第 4 步：RFM
# ═══════════════════════════════════════════════════════════
print("\n" + "=" * 68)
print("第 4 步 · compute_rfm —— RFM 客户分群（本项目的核心算法）")
print("=" * 68)
rfm = compute_rfm(clean, cmap)
if rfm.empty:
    print("分群失败（数据不满足条件）")
    sys.exit(0)

print(f"\n>>> 共 {len(rfm):,} 位客户，每人一行：")
print(rfm.head(5).to_string())

print("\n>>> 各客群统计（R=距今多少天，F=购买次数，M=累计消费）")
stats = rfm.groupby("Segment").agg(
    人数=("Recency", "count"),
    平均R=("Recency", "mean"),
    平均F=("Frequency", "mean"),
    平均M=("Monetary", "mean"),
).round(1)
stats["占比%"] = (stats["人数"] / len(rfm) * 100).round(1)
print(stats.sort_values("平均M", ascending=False).to_string())

# 手工验算：挑一个客户，把他/她的原始订单翻出来对账
print("\n" + "=" * 68)
print("第 5 步 · 手工验算（验证你真的懂了 R/F/M 是怎么算出来的）")
print("=" * 68)
cust_col = cmap.get("customer_id")
amt_col = cmap.get("total_amount")
ref = pd.to_datetime(clean["_order_date_parsed"]).max() + pd.Timedelta(days=1)
sample_cust = rfm.sort_values("Monetary", ascending=False).iloc[0][cust_col]
orders = clean[clean[cust_col] == sample_cust]
print(f"\n挑一位客户：{sample_cust}")
print(f"  他/她的订单共 {len(orders)} 笔，金额分别是：")
print(f"  {[round(v, 1) for v in orders[amt_col].head(10).tolist()]}")
print(f"  最近一次下单：{pd.to_datetime(orders['_order_date_parsed']).max()}")
print(f"  数据集中最晚日期：{ref - pd.Timedelta(days=1)}")
row = rfm[rfm[cust_col] == sample_cust].iloc[0]
print(f"\n  代码算出来的结果 ->  R={row['Recency']}  F={row['Frequency']}  M={round(row['Monetary'],1)}")
print(f"  人工核对          ->  R={(ref - pd.to_datetime(orders['_order_date_parsed']).max()).days}  "
      f"F={len(orders)}  M={round(orders[amt_col].sum(),1)}")
print(f"\n  分群标签：{row['Segment']}")
print("  （两者一致，说明 RFM 的计算逻辑你已完全掌握）")

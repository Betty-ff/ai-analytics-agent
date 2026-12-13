# -*- coding: utf-8 -*-
"""
Step 2 教学脚本：把 detect_columns 的三层循环拆成慢动作
目的：亲眼看到 "命中第一个就走人" 是怎么把 quantity 错配成 discount 的
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from analytics.auto_pipeline import COLUMN_PATTERNS

# 你的真实 CSV 列名（Kaggle_Ecommerce Data.csv，按顺序）
COLUMNS = [
    "order_id", "customer_id", "product_id", "category", "price", "discount",
    "quantity", "payment_method", "order_date", "delivered_date", "region",
    "returned", "request_date", "return_reason", "total_amount",
    "shipping_cost", "profit_margin", "customer_age", "customer_gender",
]

def trace(role, limit_col=6, limit_kw=4):
    """慢动作复现原版 detect_columns 对某个 role 的判定过程"""
    print(f"\n{'='*70}")
    print(f"角色 role = {role}")
    print(f"候选关键词（只演示前 {limit_kw} 个）: {COLUMN_PATTERNS[role][:limit_kw]}")
    print(f"{'='*70}")
    result = None
    for col in COLUMNS:                          # 第 1 层：遍历真实列
        col_lower = col.lower().strip()
        hit_kw = None
        for keyword in COLUMN_PATTERNS[role]:    # 第 2 层：遍历关键词
            kw_lower = keyword.lower().strip()
            # ↓↓↓ 就是这行判断 ↓↓↓
            if col_lower == kw_lower or kw_lower in col_lower or col_lower in kw_lower:
                hit_kw = keyword
                break                            # 跳出【关键词层】，不是外层！
        if hit_kw is not None:
            # 说明命中原因
            if hit_kw == col_lower:
                why = "完全相等"
            elif hit_kw.lower() in col_lower:
                why = f"关键词 '{hit_kw}' 出现在列名 '{col}' 里（子串）"
            else:
                why = f"列名 '{col}' 出现在关键词 '{hit_kw}' 里（反向子串）"
            print(f"  列[{COLUMNS.index(col):2d}] {col:18s} ← 命中关键词 '{hit_kw}'  ({why})")
            print(f"       >>> mapping['{role}'] = '{col}'  →  break，后面的列不再看了")
            result = col
            break                                # 跳出【列层】
    print(f"\n  最终结果: mapping['{role}'] = {result}")
    return result

print("【原版代码的判定过程回放】")
r1 = trace("quantity")
r2 = trace("total_amount")
r3 = trace("cost_price")

print(f"\n{'#'*70}")
print("对照：正确答案应该是什么？")
print(f"{'#'*70}")
print(f"  quantity     → 应该是 'quantity'   实际得到 {r1}   {'❌ 错' if r1!='quantity' else '✅'}")
print(f"  total_amount → 应该是 'total_amount' 实际得到 {r2}   {'❌ 错' if r2!='total_amount' else '✅'}")
print(f"  cost_price   → 应该是 None(无成本列) 实际得到 {r3}   {'❌ 错' if r3 is not None else '✅'}")

# 手工演示那三个 OR 条件
print(f"\n{'#'*70}")
print("三个 OR 条件单独拆解（以 discount vs count 为例）")
print(f"{'#'*70}")
col_lower, kw_lower = "discount", "count"
print(f"  col_lower = '{col_lower}'   kw_lower = '{kw_lower}'")
print(f"  ① col_lower == kw_lower           → {col_lower == kw_lower}")
print(f"  ② kw_lower in col_lower           → {kw_lower in col_lower}   ← 就是它！'count' 藏在 'dis|count|' 里")
print(f"  ③ col_lower in kw_lower           → {col_lower in kw_lower}")
print(f"  ① or ② or ③ = {col_lower == kw_lower or kw_lower in col_lower or col_lower in kw_lower}  → 判定为「命中」")

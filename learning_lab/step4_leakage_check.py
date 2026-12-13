# -*- coding: utf-8 -*-
"""
Step 4 实验：验证「把利润当特征」造成的数据泄漏有多严重
做法：同一份数据、同一个模型，只差「要不要把 profit_margin 放进特征里」
"""
import sys, os
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.model_selection import train_test_split
from sklearn.metrics import r2_score

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from analytics.auto_pipeline import detect_columns, auto_preprocess, profit_is_available

CSV = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "测试文件", "ecommerce_sales_34500.csv",
)


def run(with_profit: bool, drop_identity: bool = False):
    df = pd.read_csv(CSV)
    mapping = detect_columns(df)
    clean = auto_preprocess(df, mapping)

    amount_col = mapping["total_amount"]
    exclude = {mapping.get(r) for r in ("order_id", "customer_id", "product_id", "order_date")}
    exclude.discard(None)
    if drop_identity:
        # total_amount ≈ price × quantity × (1-discount)，把这些「算术零件」也拿掉
        exclude.update({mapping.get("quantity")})
        discard_price = True
    else:
        discard_price = False

    feats = [c for c in clean.columns
             if c not in exclude and c != amount_col
             and clean[c].dtype in ("int64", "float64", "int32", "float32")
             and ("profit" in c.lower()) == with_profit]
    if discard_price:
        feats = [c for c in feats if not any(k in c.lower() for k in ("price", "discount", "amount"))]

    X = clean[feats].fillna(0)
    y = clean[amount_col].fillna(0)
    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2, random_state=42)

    model = RandomForestRegressor(n_estimators=60, max_depth=10, random_state=42, n_jobs=-1)
    model.fit(X_tr, y_tr)
    pred = model.predict(X_te)
    r2 = r2_score(y_te, pred)

    imp = pd.Series(model.feature_importances_, index=feats).sort_values(ascending=False)
    return r2, imp


def main():
    print("目标：预测订单销售额 total_amount")
    print(f"数据：ecommerce_sales_34500.csv\n")

    r2_leak, imp_leak = run(with_profit=True)
    print("【含利润特征 —— 泄漏版】")
    print(f"  R² = {r2_leak:.4f}")
    print("  特征重要性 Top3：")
    for name, val in imp_leak.head(3).items():
        print(f"    {name:20s} {val:.3f}")

    r2_clean, imp_clean = run(with_profit=False)
    print("\n【剔除利润特征 —— 修复版】")
    print(f"  R² = {r2_clean:.4f}")
    print("  特征重要性 Top3：")
    for name, val in imp_clean.head(3).items():
        print(f"    {name:20s} {val:.3f}")

    print(f"\n差值 R² = {r2_leak - r2_clean:+.4f}")

    r2_id, imp_id = run(with_profit=False, drop_identity=True)
    print("\n【再剔除 price / quantity / discount 这些算术零件】")
    print(f"  R² = {r2_id:.4f}")
    print("  剩下来的特征：", ", ".join(imp_id.index[:8]))
    print("\n→ 这才是模型真正能「预测」出来的部分：")
    print("  前面那些接近 1 的 R²，本质上是在用公式回算销售额，不是预测。")


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
Step 3 验证脚本：用全部测试 CSV 检查修复后的 detect_columns
对比「改之前应该是什么」和「改之后实际得到什么」
"""
import sys, os, glob
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from analytics.auto_pipeline import detect_columns, auto_preprocess, profit_is_available

TEST_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "测试文件")

# 每个文件里，人工认定的正确答案（None 表示这份数据里本来就没有该列）
EXPECT = {
    "ecommerce_sales_34500.csv": {
        "total_amount": "total_amount", "quantity": "quantity",
        "cost_price": None, "shipping_fee": "shipping_cost", "returned": "returned",
    },
    "Kaggle_Ecommerce Data.csv": {
        "total_amount": "total_amount", "quantity": "quantity",
        "cost_price": None, "shipping_fee": "shipping_cost", "returned": "returned",
    },
    "olist_ecommerce_merged.csv": {
        "total_amount": "total_amount", "quantity": "quantity",
        "cost_price": None, "shipping_fee": "shipping_cost", "returned": "returned",
    },
    "SampleSuperstore.csv": {
        "total_amount": "Sales", "quantity": "Quantity", "profit_margin": "Profit",
    },
    "OnlineRetail.csv": {
        "quantity": "Quantity", "total_amount": "UnitPrice",
    },
}

def read_csv_safely(path):
    """测试文件里有非 UTF-8 编码的 CSV，依次尝试常见编码"""
    for enc in ("utf-8", "utf-8-sig", "gbk", "latin1"):
        try:
            return pd.read_csv(path, encoding=enc)
        except UnicodeDecodeError:
            continue
    raise RuntimeError(f"无法解码: {path}")


def main():
    files = sorted(glob.glob(os.path.join(TEST_DIR, "*.csv")))
    all_pass = True
    for path in files:
        name = os.path.basename(path)
        df = read_csv_safely(path)
        mapping = detect_columns(df)
        exp = EXPECT.get(name, {})
        print(f"\n{'='*74}\n{name}   ({len(df.columns)} 列, {len(df)} 行)\n{'='*74}")
        if not exp:
            print("  （无人工标注，仅打印结果）")
        for role, want in exp.items():
            got = mapping.get(role)
            ok = (got == want)
            all_pass &= ok
            print(f"  {'OK ' if ok else 'BAD'} {role:15s} 期望={str(want):15s} 实得={str(got)}")

        # 修复前后最受关注的：利润列
        try:
            clean = auto_preprocess(df.copy(), mapping)
            src = clean.attrs.get("profit_source", "unknown")
            avail = profit_is_available(clean)
            tag = {"provided": "沿用数据自带列", "computed": "按 金额−成本×数量−运费 计算",
                   "unavailable": "不可用（未估算）"}.get(src, src)
            print(f"  --> 利润来源 = {src:<12} 可用={avail}   说明：{tag}")
            if avail:
                print(f"      profit_margin 前 4 行 = {clean['profit_margin'].head(4).round(2).tolist()}")
        except Exception as e:
            print(f"  --> 预处理失败: {type(e).__name__}: {e}")

    print(f"\n{'#'*74}")
    print(f"总判定：{'全部通过' if all_pass else '有未通过项，见上方 BAD'}")
    print(f"{'#'*74}")

if __name__ == "__main__":
    main()

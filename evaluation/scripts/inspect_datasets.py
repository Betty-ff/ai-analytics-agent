"""检查测试文件目录下各数据集的行数与表头，用于批量测试选型。"""
import csv
import os

D = "test_data"
FILES = [
    "olist_ecommerce_merged.csv",
    "OnlineRetail.csv",
    "ecommerce_sales_34500.csv",
    "SampleSuperstore.csv",
    "Kaggle_Ecommerce Data.csv",
]

for f in FILES:
    p = os.path.join(D, f)
    with open(p, encoding="utf-8", errors="replace") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        rows = sum(1 for _ in reader)
    print(f"{f}: rows={rows}, cols={len(header)}")
    print(f"  header={header}")

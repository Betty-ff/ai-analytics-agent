"""Olist 9 表公开数据集获取与校验脚本（Phase 2 M2.5）。

按顺序检查：
1. --source-dir 指定的本地目录（如已手动下载的 9 张 CSV）；
2. test_data/olist/ 本地约定目录；
若未找到全部 9 张表，输出清晰的下载与摆放指引并以非零码退出（绝不用合成假表冒充）。
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQUIRED_FILES = [
    "olist_orders_dataset.csv",
    "olist_order_items_dataset.csv",
    "olist_products_dataset.csv",
    "olist_customers_dataset.csv",
    "olist_sellers_dataset.csv",
    "olist_order_payments_dataset.csv",
    "olist_order_reviews_dataset.csv",
    "olist_geolocation_dataset.csv",
    "product_category_name_translation.csv",
]


def main() -> int:
    parser = argparse.ArgumentParser(description="检查并归档 Olist 9 表原始 CSV 到 storage/benchmarks/olist/raw/")
    parser.add_argument("--source-dir", type=str, default=str(ROOT / "test_data" / "olist"))
    parser.add_argument("--dest-dir", type=str, default=str(ROOT / "storage" / "benchmarks" / "olist" / "raw"))
    args = parser.parse_args()

    src = Path(args.source_dir)
    dst = Path(args.dest_dir)
    missing = [f for f in REQUIRED_FILES if not (src / f).exists()]
    if missing:
        print("ERROR: 未找到完整的 Olist 9 表 CSV 文件。")
        print(f"已检查目录: {src}")
        print("缺失文件:")
        for f in missing:
            print(f"  - {f}")
        print("\n请从公开来源（Kaggle: olistbr/brazilian-ecommerce）下载全部 9 张 CSV 后放入上述目录，再重试。")
        return 1

    dst.mkdir(parents=True, exist_ok=True)
    for f in REQUIRED_FILES:
        target = dst / f
        if not target.exists() or target.stat().st_size != (src / f).stat().st_size:
            shutil.copy2(src / f, target)
    print(f"OK: 已归档 9 张 Olist CSV 至 {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

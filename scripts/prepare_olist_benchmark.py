"""Olist 9 表 SQLite 建库与索引脚本（Phase 2 M2.5）。"""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent

TABLE_MAP = {
    "olist_orders_dataset": "olist_orders_dataset.csv",
    "olist_order_items_dataset": "olist_order_items_dataset.csv",
    "olist_products_dataset": "olist_products_dataset.csv",
    "olist_customers_dataset": "olist_customers_dataset.csv",
    "olist_sellers_dataset": "olist_sellers_dataset.csv",
    "olist_order_payments_dataset": "olist_order_payments_dataset.csv",
    "olist_order_reviews_dataset": "olist_order_reviews_dataset.csv",
    "olist_geolocation_dataset": "olist_geolocation_dataset.csv",
    "product_category_name_translation": "product_category_name_translation.csv",
}

INDEX_SQL = [
    "CREATE INDEX IF NOT EXISTS ix_olist_orders_id ON olist_orders_dataset(order_id)",
    "CREATE INDEX IF NOT EXISTS ix_olist_orders_cust ON olist_orders_dataset(customer_id)",
    "CREATE INDEX IF NOT EXISTS ix_olist_items_order ON olist_order_items_dataset(order_id)",
    "CREATE INDEX IF NOT EXISTS ix_olist_items_prod ON olist_order_items_dataset(product_id)",
    "CREATE INDEX IF NOT EXISTS ix_olist_pay_order ON olist_order_payments_dataset(order_id)",
    "CREATE INDEX IF NOT EXISTS ix_olist_rev_order ON olist_order_reviews_dataset(order_id)",
    "CREATE INDEX IF NOT EXISTS ix_olist_cust_id ON olist_customers_dataset(customer_id)",
]


def build_olist_db(raw_dir: Path, db_path: Path) -> dict[str, int]:
    missing = [f for f in TABLE_MAP.values() if not (raw_dir / f).exists()]
    if missing:
        raise FileNotFoundError(f"缺少 Olist CSV: {missing}")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    counts: dict[str, int] = {}
    conn = sqlite3.connect(str(db_path))
    try:
        for table, csv_name in TABLE_MAP.items():
            df = pd.read_csv(raw_dir / csv_name, low_memory=False)
            df.to_sql(table, conn, index=False, if_exists="replace")
            counts[table] = int(len(df))
        for stmt in INDEX_SQL:
            conn.execute(stmt)
        conn.commit()
    finally:
        conn.close()
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description="从 9 张 Olist CSV 构建 olist_9tables.db 并建立主键索引")
    parser.add_argument("--raw-dir", type=str, default=str(ROOT / "storage" / "benchmarks" / "olist" / "raw"))
    parser.add_argument("--db-path", type=str, default=str(ROOT / "storage" / "benchmarks" / "olist" / "olist_9tables.db"))
    args = parser.parse_args()
    counts = build_olist_db(Path(args.raw_dir), Path(args.db_path))
    for k, v in counts.items():
        print(f"  {k}: {v:,} rows")
    print(f"OK: {args.db_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

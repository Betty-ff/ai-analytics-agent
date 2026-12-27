"""Build the unified built-in artifacts from data/ecommerce.db.

The four UI surfaces (overview, chat, data workbench, report) now share one
initial dataset: the 3,000-order ecommerce database.  This script materializes
the wide CSV, RFM segments and prediction models that the visual/report layers
need, so they no longer fall back to the old 34,500-row synthetic baseline.

Usage:
    python scripts/build_default_artifacts.py
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile

import pandas as pd

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from app import config  # noqa: E402
from app.analytics.auto_pipeline import run_full_pipeline  # noqa: E402

ORDER_QUERY = """
SELECT
    o.order_id,
    o.customer_id,
    o.order_date,
    MAX(p.category) AS category,
    SUM(oi.quantity) AS quantity,
    ROUND(SUM(oi.quantity * oi.unit_price - oi.discount_amount), 2) AS total_amount,
    MAX(CASE WHEN r.return_id IS NOT NULL THEN 1 ELSE 0 END) AS returned,
    MAX(c.city) AS region
FROM orders o
JOIN order_items oi ON oi.order_id = o.order_id
JOIN products p ON p.product_id = oi.product_id
JOIN customers c ON c.customer_id = o.customer_id
LEFT JOIN returns r
    ON r.order_id = o.order_id AND r.product_id = oi.product_id
GROUP BY o.order_id, o.customer_id, o.order_date
ORDER BY o.order_id
"""


def load_orders() -> pd.DataFrame:
    conn = sqlite3.connect(config.ECOMMERCE_DB_PATH)
    try:
        df = pd.read_sql_query(ORDER_QUERY, conn)
    finally:
        conn.close()
    if df.empty:
        raise RuntimeError("ecommerce.db 没有订单数据")
    return df


def main() -> int:
    output_dir = config.DEFAULT_ARTIFACTS_DIR
    os.makedirs(output_dir, exist_ok=True)

    df = load_orders()
    print(f"从 {config.ECOMMERCE_DB_PATH} 聚合出 {len(df):,} 笔订单")
    print(f"输出目录: {output_dir}")

    with tempfile.TemporaryDirectory(prefix="default_artifacts_") as tmp:
        csv_path = os.path.join(tmp, "ecommerce_orders.csv")
        df.to_csv(csv_path, index=False, encoding="utf-8-sig")
        results = run_full_pipeline(
            csv_path,
            output_dir=output_dir,
            time_budget=config.AUTOML_TIME_BUDGET,
        )

    required = [
        "预处理结果.csv",
        "customer_segments.csv",
        "column_mapping.json",
        "feature_names.pkl",
        "sales_predictor.pkl",
        "return_predictor.pkl",
    ]
    missing = [
        name for name in required
        if not os.path.exists(os.path.join(output_dir, name))
    ]
    if missing:
        print(f"❌ 缺少产物: {', '.join(missing)}")
        return 1

    cleaned = pd.read_csv(os.path.join(output_dir, "预处理结果.csv"))
    print(f"✅ 默认产物已生成: {len(cleaned):,} 行 × {len(cleaned.columns)} 列")
    print(f"   清洗数据: {results.get('cleaned_path')}")
    print(f"   RFM 客户: {results.get('rfm_rows')}")
    print(f"   模型产物: {results.get('artifacts_ok')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

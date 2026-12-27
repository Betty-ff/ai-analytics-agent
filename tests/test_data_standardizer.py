import json
import sqlite3
import unittest
from pathlib import Path

import pandas as pd

from app import config
from app.sql_rag.data_standardizer import (
    activate_wide_data_source,
    build_wide_db,
    standardize_dataframe,
)
from app.sql_rag.metrics import execute_metric, select_metric

WIDE_METRICS = json.loads(
    Path(config.WIDE_METRICS_PATH).read_text(encoding="utf-8")
)


def _make_df() -> pd.DataFrame:
    """构造一个小电商订单 DataFrame（英文列名）。"""
    return pd.DataFrame({
        "order_id": ["A1", "A2", "A3", "A4"],
        "order_date": ["2024-01-10", "2024-01-12", "2024-02-05", "2024-02-08"],
        "customer_id": ["C1", "C2", "C1", "C3"],
        "category": ["Electronics", "Pet", "Electronics", "Beauty"],
        "quantity": [2, 1, 3, 1],
        "total_amount": [100.0, 50.0, 300.0, 80.0],
        "returned": [0, 1, 0, 0],
    })


class StandardizeDataframeTests(unittest.TestCase):
    def test_standardizes_english_columns(self):
        std, mapping = standardize_dataframe(_make_df())
        self.assertIn("total_amount", std.columns)
        self.assertIn("order_date", std.columns)
        self.assertEqual(mapping["total_amount"], "total_amount")

    def test_standardizes_chinese_alias_columns(self):
        df = pd.DataFrame({
            "订单号": ["A1", "A2"],
            "日期": ["2024-01-01", "2024-01-02"],
            "品类": ["Pet", "Beauty"],
            "金额": [10.0, 20.0],
        })
        std, mapping = standardize_dataframe(df)
        self.assertIn("order_id", std.columns)
        self.assertIn("category", std.columns)
        self.assertEqual(mapping["total_amount"], "金额")

    def test_date_normalized_to_iso_string(self):
        std, _ = standardize_dataframe(_make_df())
        self.assertEqual(std["order_date"].iloc[0], "2024-01-10")

    def test_returned_normalized_to_0_1(self):
        std, _ = standardize_dataframe(_make_df())
        self.assertEqual(sorted(std["returned"].unique()), [0, 1])


class BuildWideDbTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(config.WIDE_DB_PATH).parent / "_test_wide.db"
        if self.tmp.exists():
            self.tmp.unlink()

    def tearDown(self):
        if self.tmp.exists():
            self.tmp.unlink()

    def test_build_wide_db_creates_sales_table(self):
        build_wide_db(_make_df(), self.tmp)
        conn = sqlite3.connect(str(self.tmp))
        try:
            row = conn.execute(
                "SELECT COUNT(*), SUM(total_amount) FROM sales"
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(row[0], 4)
        self.assertAlmostEqual(row[1], 530.0, places=6)

    def test_build_wide_db_is_idempotent(self):
        build_wide_db(_make_df(), self.tmp)
        build_wide_db(_make_df(), self.tmp)  # 再跑一次不应重复插入
        conn = sqlite3.connect(str(self.tmp))
        try:
            count = conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(count, 4)


class DataSourceSwitchTests(unittest.TestCase):
    def tearDown(self):
        config.reset_builtin_data_source()

    def test_activate_switches_db_and_metrics(self):
        std, _ = activate_wide_data_source(_make_df())
        self.assertEqual(len(std), 4)
        self.assertNotEqual(config.get_active_db_path(), config.ECOMMERCE_DB_PATH)
        self.assertEqual(
            config.get_active_metrics_path(), config.WIDE_METRICS_PATH
        )

    def test_gmv_question_answered_by_wide_metric(self):
        activate_wide_data_source(_make_df())
        metric = select_metric("GMV 是多少", WIDE_METRICS)
        self.assertIsNotNone(metric)
        result = execute_metric(metric, config.get_active_db_path())
        self.assertEqual(result["status"], "ok")
        self.assertAlmostEqual(float(result["rows"][0][0]), 530.0, places=6)

    def test_category_question_answered_by_wide_metric(self):
        activate_wide_data_source(_make_df())
        metric = select_metric("哪个品类卖得最多", WIDE_METRICS)
        self.assertIsNotNone(metric)
        result = execute_metric(metric, config.get_active_db_path())
        self.assertEqual(result["status"], "ok")
        # Electronics 400 > Pet 50 > Beauty 80，最高品类应为 Electronics
        top_category = result["rows"][0][0]
        self.assertEqual(top_category, "Electronics")

    def test_reset_restores_builtin_db(self):
        activate_wide_data_source(_make_df())
        config.reset_builtin_data_source()
        self.assertEqual(config.get_active_db_path(), config.ECOMMERCE_DB_PATH)
        self.assertEqual(config.get_active_metrics_path(), config.SQL_METRICS_PATH)


class WideMetricsTests(unittest.TestCase):
    def test_wide_metrics_have_required_fields(self):
        for metric in WIDE_METRICS:
            self.assertIn("id", metric)
            self.assertIn("sql", metric)
            self.assertIn("keywords", metric)
            self.assertIn("sales", metric["sql"])  # 宽表单表

    def test_wide_metrics_have_core_metrics(self):
        ids = {m["id"] for m in WIDE_METRICS}
        for expected in ("wide_gmv", "wide_orders", "wide_return_rate",
                         "wide_category_sales", "wide_monthly_gmv"):
            self.assertIn(expected, ids)


if __name__ == "__main__":
    unittest.main()

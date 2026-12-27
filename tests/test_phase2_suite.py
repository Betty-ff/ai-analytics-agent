"""Phase 2 综合单元测试（覆盖目录分区、M2.1 导入与时序、M2.2 DSL 与语义验证器、M2.3 报告治理、M2.4 OLAP）。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from app import config
from app.analytics.auto_pipeline import (
    COLUMN_PATTERNS,
    detect_columns_with_confidence,
    forecast_gmv_series,
    train_automl_models,
)
from app.analytics.overview_metrics import (
    OverviewQueryFilter,
    build_overview_payload_for_dataset,
    query_overview_olap,
)
from app.core.auth import AuthService
from app.core.meta_db import MetaDatabase
from app.core.tenant_context import TenantContext, TenantStore
from app.sql_rag.semantic_layer import (
    SemanticLayerError,
    compile_query_plan_sql,
    load_dimensions,
    load_measures,
    validate_query_plan,
)
from app.sql_rag.sql_semantic_verifier import diagnose_query_result, verify_sql_semantics


class TestPhase2Suite(unittest.TestCase):
    def test_knowledge_builtin_partition_and_resolver(self) -> None:
        self.assertTrue((Path(config.KNOWLEDGE_BUILTIN_DIR) / "metrics.json").exists())
        self.assertTrue((Path(config.KNOWLEDGE_OLIST_DIR) / "schema_card.md").exists())
        resolved = config.resolve_knowledge_file("metrics.json", schema_pack="builtin")
        self.assertIn("builtin", Path(resolved).parts)
        self.assertTrue(Path(resolved).exists())

    def test_m21_expanded_patterns_confidence_and_forecast(self) -> None:
        self.assertGreaterEqual(len(COLUMN_PATTERNS), 30)
        df = pd.DataFrame(
            {
                "order_date": pd.date_range("2025-01-01", periods=10, freq="W").strftime("%Y-%m-%d"),
                "total_amount": [100.0 + i * 25.0 for i in range(10)],
                "mystery_col": ["a", "b"] * 5,
            }
        )
        res = detect_columns_with_confidence(
            df,
            model_callable=lambda _p: '{"channel": "mystery_col"}',
        )
        self.assertEqual(res["mapping"]["order_date"], "order_date")
        self.assertEqual(res["mapping"]["total_amount"], "total_amount")
        self.assertEqual(res["mapping"]["channel"], "mystery_col")
        self.assertEqual(res["sources"]["mystery_col"], "llm")

        fc = forecast_gmv_series(df, res["mapping"], freq="W", horizon=4)
        self.assertFalse(fc["skipped"])
        self.assertEqual(len(fc["forecast"]), 4)
        self.assertGreater(fc["forecast"][0]["predicted_gmv"], 0.0)

        # 极小样本（<30 行）应优雅跳过而不抛 ValueError
        with tempfile.TemporaryDirectory() as tmp:
            small_res = train_automl_models(df, res["mapping"], time_budget=2, output_dir=tmp)
            self.assertTrue(small_res["regression"].get("skipped"))

    def test_m22_query_plan_dsl_and_injection_guard(self) -> None:
        measures = load_measures()
        dimensions = load_dimensions()
        plan = {
            "measures": ["gmv"],
            "dimensions": ["month"],
            "filters": [
                {"dim": "city", "op": "in", "values": ["Guangzhou", "Shenzhen"]},
            ],
            "time_grain": "month",
            "comparison": "mom",
            "order_by": {"field": "gmv", "dir": "desc"},
            "limit": 10,
        }
        validated = validate_query_plan(plan, measures, dimensions)
        sql, params = compile_query_plan_sql(validated)
        self.assertIn("LAG(gmv, 1)", sql)
        self.assertIn("LIMIT 10", sql)
        self.assertEqual(params, ["Guangzhou", "Shenzhen"])

        # 非法字段/操作符/越界 limit 必拦截
        with self.assertRaises(SemanticLayerError):
            validate_query_plan(
                {"measures": ["gmv"], "filters": [{"dim": "city; DROP TABLE orders", "op": "eq", "values": "x"}]},
                measures,
                dimensions,
            )
        with self.assertRaises(SemanticLayerError):
            validate_query_plan({"measures": ["gmv"], "limit": 999}, measures, dimensions)

    def test_m22_l3_semantic_verifier_catches_fanout_and_enum_mismatch(self) -> None:
        bad_sql = (
            "SELECT COUNT(*), SUM(o.coupon_amount) "
            "FROM orders o JOIN order_items oi ON oi.order_id = o.order_id "
            "WHERE c.city = '广州'"
        )
        warns = verify_sql_semantics(bad_sql)
        codes = {w["code"] for w in warns}
        self.assertIn("JOIN_FANOUT_SUM", codes)
        self.assertIn("NON_DISTINCT_COUNT_STAR", codes)

        diag = diagnose_query_result(
            "SELECT * FROM customers WHERE city = '广州'",
            [],
            db_path=config.ECOMMERCE_DB_PATH,
        )
        self.assertTrue(any("Guangzhou" in n or "0 行" in n for n in diag))

    def test_m23_report_title_expiry_and_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mdb = MetaDatabase(f"sqlite:///{tmp_path / 'meta.db'}")
            auth = AuthService(mdb, secret_key="p2-test-secret")
            store = TenantStore(mdb, tenant_root=tmp_path / "ws")
            info = auth.register("p2user", "Pass1234")
            ctx = TenantContext(user_id=info["user_id"], workspace_id=info["workspace_id"], username="p2user")
            try:
                conv = store.create_conversation(ctx, title="长对话")
                store.update_conversation_summary(ctx, conv["id"], "前情提要：用户关注 Home 品类 GMV。")
                self.assertIn("Home", store.get_conversation_summary(ctx, conv["id"]))

                rec = store.save_report_record(
                    ctx,
                    dataset_id=None,
                    sections=["overview"],
                    use_llm=False,
                    cache_key="k1",
                    title="Q1经营复盘",
                    retention_days=30,
                )
                self.assertEqual(rec["title"], "Q1经营复盘")
                reps = store.list_reports(ctx)
                self.assertEqual(reps[0]["title"], "Q1经营复盘")
            finally:
                mdb.close()

    def test_m24_overview_payload_bug_fixed_and_olap_works(self) -> None:
        payload = build_overview_payload_for_dataset(
            db_path=config.ECOMMERCE_DB_PATH,
            metrics_path=config.SQL_METRICS_PATH,
            artifacts_dir=config.DEFAULT_ARTIFACTS_DIR,
        )
        self.assertIn("basis_label", payload)
        self.assertIn("footnote", payload)
        self.assertIn("有效订单", payload["basis_label"])

        olap_q = query_overview_olap(
            db_path=config.ECOMMERCE_DB_PATH,
            metrics_path=config.SQL_METRICS_PATH,
            artifacts_dir=config.DEFAULT_ARTIFACTS_DIR,
            schema_pack="builtin",
            filters=OverviewQueryFilter(time_grain="quarter", category="Home", drill_level="category->product"),
        )
        self.assertEqual(olap_q["time_grain"], "quarter")
        self.assertGreater(olap_q["total_orders"], 0)
        self.assertGreater(len(olap_q["drill_rows"]), 0)

    def test_m24_overview_scenes_five_categories_and_rollup_consistency(self) -> None:
        from app.analytics.overview_metrics import get_overview_filter_options, query_overview_scenes

        opts = get_overview_filter_options(config.ECOMMERCE_DB_PATH, schema_pack="builtin")
        self.assertTrue(len(opts["channels"]) > 0)
        self.assertTrue(len(opts["regions"]) > 0)
        self.assertTrue(len(opts["categories"]) > 0)

        s_month = query_overview_scenes(
            config.ECOMMERCE_DB_PATH,
            config.DEFAULT_ARTIFACTS_DIR,
            schema_pack="builtin",
            filters=OverviewQueryFilter(time_grain="month"),
        )
        s_year = query_overview_scenes(
            config.ECOMMERCE_DB_PATH,
            config.DEFAULT_ARTIFACTS_DIR,
            schema_pack="builtin",
            filters=OverviewQueryFilter(time_grain="year"),
        )
        # 上卷到年与按月总 GMV / 订单数必须一致
        self.assertAlmostEqual(s_month["summary"]["total_gmv"], s_year["summary"]["total_gmv"], places=1)
        self.assertEqual(s_month["summary"]["total_orders"], s_year["summary"]["total_orders"])
        self.assertTrue(len(s_month["by_channel"]) > 0)
        self.assertTrue(len(s_month["by_city"]) > 0)
        self.assertTrue(len(s_month["by_category"]) > 0)
        self.assertTrue(len(s_month["drill_products"]) > 0)
        self.assertTrue(len(s_month["by_cat_return"]) > 0)
        self.assertTrue(len(s_month["by_return_reason"]) > 0)

        # 切片 + 下钻到 Home 品类后，所有下钻商品都必须属于 Home
        s_home = query_overview_scenes(
            config.ECOMMERCE_DB_PATH,
            config.DEFAULT_ARTIFACTS_DIR,
            schema_pack="builtin",
            filters=OverviewQueryFilter(time_grain="month", category="Home", drill_level="category->product"),
        )
        self.assertTrue(all(row[1] == "Home" for row in s_home["drill_products"]))
        self.assertLess(s_home["summary"]["total_gmv"], s_month["summary"]["total_gmv"])


if __name__ == "__main__":
    unittest.main()

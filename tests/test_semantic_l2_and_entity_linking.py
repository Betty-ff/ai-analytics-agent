"""Unit tests for 2A: L2 semantic layer unlock (olist/custom) & Entity Value Linking."""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import config
from app.core.tools import build_tools_for_dataset
from app.sql_rag.agent_tool import create_sql_query_tool
from app.sql_rag.entity_linking import (
    clear_entity_index_cache,
    format_entity_hints_block,
    has_filter_entity_match,
    link_question_entities,
)
from app.sql_rag.orchestrator import run_text_to_sql
from app.sql_rag.semantic_layer import (
    SemanticLayerError,
    build_sql,
    build_wide_semantic_catalog,
    compile_query_plan_sql,
    run_semantic_query,
    validate_query_plan,
    validate_semantic_intent,
)
from app.sql_rag.text_to_sql import build_text_to_sql_prompt


def _create_olist_fixture(db_path: Path) -> None:
    """Create a minimal mode-faithful Olist 9-table SQLite fixture (no evaluation/fixtures/)."""
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE olist_orders_dataset (
                order_id TEXT PRIMARY KEY,
                customer_id TEXT,
                order_status TEXT,
                order_purchase_timestamp TEXT
            );
            CREATE TABLE olist_order_items_dataset (
                order_id TEXT,
                order_item_id INTEGER,
                product_id TEXT,
                seller_id TEXT,
                price REAL,
                freight_value REAL
            );
            CREATE TABLE olist_order_payments_dataset (
                order_id TEXT,
                payment_sequential INTEGER,
                payment_type TEXT,
                payment_installments INTEGER,
                payment_value REAL
            );
            CREATE TABLE olist_order_reviews_dataset (
                review_id TEXT,
                order_id TEXT,
                review_score INTEGER
            );
            CREATE TABLE olist_customers_dataset (
                customer_id TEXT PRIMARY KEY,
                customer_unique_id TEXT,
                customer_city TEXT,
                customer_state TEXT
            );
            CREATE TABLE olist_products_dataset (
                product_id TEXT PRIMARY KEY,
                product_category_name TEXT
            );
            CREATE TABLE olist_sellers_dataset (
                seller_id TEXT PRIMARY KEY,
                seller_city TEXT,
                seller_state TEXT
            );
            CREATE TABLE product_category_name_translation (
                product_category_name TEXT PRIMARY KEY,
                product_category_name_english TEXT
            );

            INSERT INTO product_category_name_translation VALUES
                ('beleza_saude', 'health_beauty'),
                ('informatica_acessorios', 'computers_accessories');

            INSERT INTO olist_products_dataset VALUES
                ('p1', 'beleza_saude'),
                ('p2', 'informatica_acessorios');

            INSERT INTO olist_sellers_dataset VALUES
                ('s1', 'sao paulo', 'SP'),
                ('s2', 'curitiba', 'PR');

            INSERT INTO olist_customers_dataset VALUES
                ('c1', 'cu_1', 'sao paulo', 'SP'),
                ('c2', 'cu_1', 'sao paulo', 'SP'),
                ('c3', 'cu_2', 'rio de janeiro', 'RJ');

            INSERT INTO olist_orders_dataset VALUES
                ('o1', 'c1', 'delivered', '2018-01-10 10:00:00'),
                ('o2', 'c2', 'delivered', '2018-02-12 14:00:00'),
                ('o3', 'c3', 'canceled',  '2018-02-15 09:00:00');

            INSERT INTO olist_order_items_dataset VALUES
                ('o1', 1, 'p1', 's1', 100.0, 15.0),
                ('o1', 2, 'p2', 's2', 200.0, 20.0),
                ('o2', 1, 'p1', 's1', 150.0, 10.0),
                ('o3', 1, 'p2', 's2', 999.0, 50.0);

            INSERT INTO olist_order_payments_dataset VALUES
                ('o1', 1, 'credit_card', 2, 200.0),
                ('o1', 2, 'voucher', 1, 135.0),
                ('o2', 1, 'boleto', 1, 160.0),
                ('o3', 1, 'credit_card', 1, 1049.0);

            INSERT INTO olist_order_reviews_dataset VALUES
                ('r1', 'o1', 5),
                ('r2', 'o2', 3);
            """
        )
        conn.commit()
    finally:
        conn.close()


def _create_wide_fixture(db_path: Path, *, include_optional: bool = True) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        if include_optional:
            conn.executescript(
                """
                CREATE TABLE sales (
                    order_id TEXT,
                    order_date TEXT,
                    customer_id TEXT,
                    product_id TEXT,
                    category TEXT,
                    region TEXT,
                    quantity REAL,
                    total_amount REAL,
                    returned INTEGER
                );
                INSERT INTO sales VALUES
                    ('O1', '2025-01-10', 'C1', 'P1', '家居', '华东', 2, 300.0, 0),
                    ('O1', '2025-01-10', 'C1', 'P2', '数码', '华东', 1, 500.0, 1),
                    ('O2', '2025-02-15', 'C2', 'P1', '家居', '华南', 3, 450.0, 0);
                """
            )
        else:
            # Missing returned and region columns
            conn.executescript(
                """
                CREATE TABLE sales (
                    order_id TEXT,
                    order_date TEXT,
                    category TEXT,
                    total_amount REAL
                );
                INSERT INTO sales VALUES
                    ('O1', '2025-01-10', '美妆', 120.0),
                    ('O2', '2025-02-01', '数码', 280.0);
                """
            )
        conn.commit()
    finally:
        conn.close()


class TestSemanticL2OlistAndCustom(unittest.TestCase):
    def setUp(self) -> None:
        clear_entity_index_cache()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.olist_db = self.root / "olist.db"
        self.wide_full_db = self.root / "wide_full.db"
        self.wide_min_db = self.root / "wide_min.db"
        _create_olist_fixture(self.olist_db)
        _create_wide_fixture(self.wide_full_db, include_optional=True)
        _create_wide_fixture(self.wide_min_db, include_optional=False)

        self.olist_measures = json.loads(
            Path(config.resolve_knowledge_file("measures.json", "olist")).read_text(encoding="utf-8")
        )
        self.olist_dims = json.loads(
            Path(config.resolve_knowledge_file("dimensions.json", "olist")).read_text(encoding="utf-8")
        )

    def tearDown(self) -> None:
        clear_entity_index_cache()
        self._tmp.cleanup()

    def test_olist_l2_combinations_and_anti_fanout(self) -> None:
        # GMV by category uses delivered filter and English translation
        v_cat = validate_semantic_intent(
            {"measure_id": "olist_gmv", "dimension_id": "category", "aggregation": "full"},
            self.olist_measures,
            self.olist_dims,
        )
        sql_cat = build_sql(v_cat, schema_pack="olist")
        self.assertIn("o.order_status = 'delivered'", sql_cat)
        self.assertIn("product_category_name_translation", sql_cat)
        self.assertNotIn("olist_order_payments_dataset", sql_cat)

        res_cat = run_semantic_query(
            "各品类商品成交额",
            lambda _p: '{"measure_id": "olist_gmv", "dimension_id": "category", "aggregation": "full"}',
            self.olist_db,
            measures=self.olist_measures,
            dimensions=self.olist_dims,
            schema_pack="olist",
        )
        self.assertEqual(res_cat["status"], "ok")
        self.assertEqual(res_cat["source"], "semantic_layer")
        by_cat = dict(res_cat["rows"])
        self.assertAlmostEqual(by_cat["health_beauty"], 250.0, places=2)
        self.assertAlmostEqual(by_cat["computers_accessories"], 200.0, places=2)

        # Payment by payment_type has no fanout and excludes canceled o3
        res_pay = run_semantic_query(
            "各支付方式支付总额",
            lambda _p: '{"measure_id": "olist_payment_value", "dimension_id": "payment_type", "aggregation": "full"}',
            self.olist_db,
            measures=self.olist_measures,
            dimensions=self.olist_dims,
            schema_pack="olist",
        )
        self.assertEqual(res_pay["status"], "ok")
        by_pay = dict(res_pay["rows"])
        self.assertAlmostEqual(by_pay["credit_card"], 200.0, places=2)
        self.assertAlmostEqual(by_pay["voucher"], 135.0, places=2)
        self.assertAlmostEqual(by_pay["boleto"], 160.0, places=2)

        # Unique customers by customer_state deduplicates cu_1
        res_cust = run_semantic_query(
            "各州去重客户数",
            lambda _p: '{"measure_id": "olist_customers", "dimension_id": "customer_state", "aggregation": "full"}',
            self.olist_db,
            measures=self.olist_measures,
            dimensions=self.olist_dims,
            schema_pack="olist",
        )
        self.assertEqual(res_cust["status"], "ok")
        self.assertEqual(res_cust["rows"], [("SP", 1)])

        # Reviews by customer_state
        res_rev = run_semantic_query(
            "各州平均评价分",
            lambda _p: '{"measure_id": "olist_avg_review_score", "dimension_id": "customer_state", "aggregation": "full"}',
            self.olist_db,
            measures=self.olist_measures,
            dimensions=self.olist_dims,
            schema_pack="olist",
        )
        self.assertEqual(res_rev["status"], "ok")
        self.assertAlmostEqual(res_rev["rows"][0][1], 4.0, places=2)

        # Fanout prevention: payment_value x category MUST be rejected by allowlist
        with self.assertRaisesRegex(SemanticLayerError, "allowed_dimensions"):
            validate_semantic_intent(
                {"measure_id": "olist_payment_value", "dimension_id": "category", "aggregation": "full"},
                self.olist_measures,
                self.olist_dims,
            )

        # Fanout prevention: avg_review_score x payment_type MUST be rejected
        with self.assertRaisesRegex(SemanticLayerError, "allowed_dimensions"):
            validate_semantic_intent(
                {"measure_id": "olist_avg_review_score", "dimension_id": "payment_type", "aggregation": "full"},
                self.olist_measures,
                self.olist_dims,
            )

        # Query Plan DSL v2 uses Olist delivered filter
        plan = validate_query_plan(
            {
                "measures": ["olist_gmv"],
                "dimensions": ["customer_state"],
                "filters": [{"dim": "customer_state", "op": "eq", "values": "SP"}],
            },
            self.olist_measures,
            self.olist_dims,
        )
        dsl_sql, params = compile_query_plan_sql(plan, schema_pack="olist")
        self.assertIn("o.order_status = 'delivered'", dsl_sql)
        self.assertEqual(params, ["SP"])

    def test_agent_tool_routes_olist_through_l2_semantic_layer(self) -> None:
        def fake_llm(prompt: str) -> str:
            if "指标路由器" in prompt:
                return "UNSUPPORTED"
            if "拆解器" in prompt:
                return '{"measure_id": "olist_freight", "dimension_id": "seller_state", "aggregation": "full"}'
            raise AssertionError(f"Should not reach Text-to-SQL for L2-covered question: {prompt[:120]}")

        tool = create_sql_query_tool(
            self.olist_db,
            "schema",
            fake_llm,
            metrics=[],
            measures=self.olist_measures,
            dimensions=self.olist_dims,
            schema_pack="olist",
        )
        payload = json.loads(tool.invoke({"question": "各卖家州运费总额"}))
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["source"], "semantic_layer")
        self.assertEqual(payload["measure_id"], "olist_freight")
        self.assertEqual(payload["dimension_id"], "seller_state")
        by_seller = dict(payload["rows"])
        self.assertAlmostEqual(by_seller["SP"], 25.0, places=2)
        self.assertAlmostEqual(by_seller["PR"], 20.0, places=2)

    def test_wide_table_l2_full_and_missing_columns(self) -> None:
        # Full wide table exposes all expected measures & dimensions
        m_full, d_full = build_wide_semantic_catalog(self.wide_full_db, "sales")
        m_ids = {m["id"] for m in m_full}
        d_ids = {d["id"] for d in d_full}
        self.assertTrue({"gmv", "order_count", "units_sold", "customer_count", "product_count", "return_count"} <= m_ids)
        self.assertTrue({"category", "region", "month", "product", "returned"} <= d_ids)

        res = run_semantic_query(
            "各地区销售额",
            lambda _p: '{"measure_id": "gmv", "dimension_id": "region", "aggregation": "full"}',
            self.wide_full_db,
            measures=m_full,
            dimensions=d_full,
            schema_pack="custom",
        )
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["source"], "semantic_layer")
        by_reg = dict(res["rows"])
        self.assertAlmostEqual(by_reg["华东"], 800.0, places=2)
        self.assertAlmostEqual(by_reg["华南"], 450.0, places=2)

        # Minimal wide table exposes only columns present (order_id -> order_count, total_amount -> gmv)
        m_min, d_min = build_wide_semantic_catalog(self.wide_min_db, "sales")
        self.assertEqual({m["id"] for m in m_min}, {"gmv", "order_count"})
        self.assertEqual({d["id"] for d in d_min}, {"category", "month"})

        # build_tools_for_dataset wires custom wide L2 cleanly
        tools = build_tools_for_dataset(
            db_path=self.wide_full_db,
            artifacts_dir=self.root,
            is_dynamic=True,
            schema_pack="custom",
            workspace_id="ws_test",
            dataset_id="ds_wide",
        )
        sql_tool = next(t for t in tools if t.name == "query_ecommerce_database")
        self.assertIsNotNone(sql_tool)


class TestEntityValueLinking(unittest.TestCase):
    def setUp(self) -> None:
        clear_entity_index_cache()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.olist_db = self.root / "olist.db"
        self.wide_db = self.root / "wide.db"
        _create_olist_fixture(self.olist_db)
        _create_wide_fixture(self.wide_db, include_optional=True)

    def tearDown(self) -> None:
        clear_entity_index_cache()
        self._tmp.cleanup()

    def test_builtin_bilingual_aliases_and_fuzzy_matching(self) -> None:
        matches = link_question_entities(
            "广州美妆品类通过自然流量渠道的销售额",
            config.ECOMMERCE_DB_PATH,
            schema_pack="builtin",
        )
        triples = {(m.table, m.column, m.canonical_value) for m in matches}
        self.assertIn(("customers", "city", "Guangzhou"), triples)
        self.assertIn(("products", "category", "Beauty"), triples)
        self.assertTrue(any(c == "channel" and v == "organic" for _, c, v in triples))
        self.assertTrue(has_filter_entity_match(matches, "广州美妆品类通过自然流量渠道的销售额"))

        # Conservative fuzzy match fixes small typo
        fuzzy = link_question_entities("Guangzou sales", config.ECOMMERCE_DB_PATH, schema_pack="builtin")
        self.assertTrue(any(m.canonical_value == "Guangzhou" and m.match_type == "fuzzy" for m in fuzzy))

    def test_olist_aliases_and_two_letter_code_boundary_guard(self) -> None:
        matches = link_question_entities(
            "圣保罗州用信用卡购买健康美妆品类的订单数",
            self.olist_db,
            schema_pack="olist",
        )
        pairs = {(m.column, m.canonical_value) for m in matches}
        self.assertIn(("customer_state", "SP"), pairs)
        self.assertIn(("payment_type", "credit_card"), pairs)
        self.assertIn(("product_category_name_english", "health_beauty"), pairs)

        # Lowercase 'sp' inside normal English word MUST NOT trigger SP state match
        no_false = link_question_entities("What is the average spending?", self.olist_db, schema_pack="olist")
        self.assertFalse(any(m.canonical_value == "SP" for m in no_false))

        # Status word inside metric/grouping header must not falsely mark entity filter
        status_only = link_question_entities("已送达订单数是多少？", self.olist_db, schema_pack="olist")
        self.assertFalse(has_filter_entity_match(status_only, "已送达订单数是多少？"))

    def test_custom_wide_chinese_enum_discovery_and_cache_invalidation(self) -> None:
        matches = link_question_entities("华东地区家居品类卖了多少？", self.wide_db, schema_pack="custom")
        pairs = {(m.column, m.canonical_value) for m in matches}
        self.assertIn(("region", "华东"), pairs)
        self.assertIn(("category", "家居"), pairs)

        # Modify DB with a new region value and bump mtime -> cache must invalidate
        conn = sqlite3.connect(str(self.wide_db))
        conn.execute(
            "INSERT INTO sales VALUES ('O3', '2025-03-01', 'C3', 'P3', '户外', '西北', 1, 220.0, 0)"
        )
        conn.commit()
        conn.close()
        stat = self.wide_db.stat()
        os.utime(self.wide_db, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))

        matches_after = link_question_entities("西北地区户外销售额", self.wide_db, schema_pack="custom")
        pairs_after = {(m.column, m.canonical_value) for m in matches_after}
        self.assertIn(("region", "西北"), pairs_after)
        self.assertIn(("category", "户外"), pairs_after)

    def test_prompt_injection_and_run_text_to_sql_end_to_end(self) -> None:
        matches = link_question_entities("圣保罗州信用卡支付金额", self.olist_db, schema_pack="olist")
        block = format_entity_hints_block(matches)
        self.assertIn("SP", block)
        self.assertIn("credit_card", block)

        prompt = build_text_to_sql_prompt("圣保罗州信用卡支付金额", "## schema", entity_hints=matches)
        self.assertIn("实体值链接提示", prompt)
        self.assertIn("'SP'", prompt)

        captured = []

        def fake_model(p: str) -> str:
            captured.append(p)
            return (
                "SELECT ROUND(SUM(op.payment_value), 2) AS total_pay "
                "FROM olist_order_payments_dataset op "
                "JOIN olist_orders_dataset o ON op.order_id = o.order_id "
                "JOIN olist_customers_dataset c ON o.customer_id = c.customer_id "
                "WHERE c.customer_state = 'SP' AND op.payment_type = 'credit_card';"
            )

        out = run_text_to_sql(
            "圣保罗州信用卡支付金额",
            "## olist schema",
            self.olist_db,
            fake_model,
            schema_pack="olist",
        )
        self.assertEqual(out["status"], "ok")
        self.assertAlmostEqual(out["rows"][0][0], 200.0, places=2)
        self.assertIn("实体值链接提示", captured[0])
        self.assertTrue(any(m["canonical_value"] == "SP" for m in out.get("entity_links", [])))

    def test_custom_entity_filter_bypasses_l1_and_l2_into_l3(self) -> None:
        calls = []

        def fake_model(p: str) -> str:
            if "指标路由器" in p:
                calls.append("L1")
                return '{"metric_id": "wide_gmv"}'
            if "拆解器" in p:
                calls.append("L2")
                return '{"measure_id": "gmv", "dimension_id": null, "aggregation": null}'
            calls.append("L3")
            return "SELECT ROUND(SUM(total_amount), 2) AS gmv FROM sales WHERE region = '华东';"

        wide_metrics = json.loads(Path(config.WIDE_METRICS_PATH).read_text(encoding="utf-8"))
        m_full, d_full = build_wide_semantic_catalog(self.wide_db, "sales")
        tool = create_sql_query_tool(
            self.wide_db,
            "## sales schema",
            fake_model,
            metrics=wide_metrics,
            measures=m_full,
            dimensions=d_full,
            schema_pack="custom",
        )
        payload = json.loads(tool.invoke({"question": "华东的销售额是多少"}))
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["source"], "text_to_sql")
        self.assertAlmostEqual(payload["rows"][0][0], 800.0, places=2)
        self.assertIn("L3", calls)


if __name__ == "__main__":
    unittest.main()

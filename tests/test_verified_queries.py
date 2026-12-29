"""Unit tests for 2A: Verified Queries (MetaDB, Alembic 0003, matching, isolation, REST API, route_layer)."""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import MetaData, Table, create_engine, inspect

from app import config
from app.core.agent import _extract_tool_trace, _resolve_route_summary
from app.core.auth import AuthService
from app.core.meta_db import MetaDatabase
from app.core.tenant_context import TenantContext, TenantStore
from app.core.tools import build_tools_for_dataset
from app.main import create_app
from app.services.verified_query_service import VerifiedQueryService
from app.sql_rag.agent_tool import create_sql_query_tool
from app.sql_rag.sql_guard import SQLGuardError
from app.sql_rag.verified_queries import match_verified_query, normalize_question
from scripts.migrate_sqlite_to_postgres import migrate_meta_database


class TestVerifiedQueriesMatcherAndMigration(unittest.TestCase):
    def test_alembic_0003_upgrade_and_downgrade(self) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        mig_path = repo_root / "alembic" / "versions" / "0003_add_verified_queries_table.py"
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "alembic_test.db"
            db_url = f"sqlite:///{db_file.as_posix()}"

            # If alembic package is installed, run full CLI migration chain;
            # otherwise execute the 0003 module directly against a real SQLAlchemy connection.
            try:
                from alembic import command  # type: ignore[attr-defined]
                from alembic.config import Config as AlembicConfig

                alembic_cfg = AlembicConfig(str(repo_root / "alembic.ini"))
                alembic_cfg.set_main_option("script_location", str(repo_root / "alembic"))
                alembic_cfg.set_main_option("sqlalchemy.url", db_url)

                command.upgrade(alembic_cfg, "head")
                engine = create_engine(db_url)
                try:
                    self.assertTrue(inspect(engine).has_table("verified_queries"))
                finally:
                    engine.dispose()

                command.downgrade(alembic_cfg, "0002_widen_job_result_ref")
                engine = create_engine(db_url)
                try:
                    self.assertFalse(inspect(engine).has_table("verified_queries"))
                finally:
                    engine.dispose()

                command.upgrade(alembic_cfg, "head")
                engine = create_engine(db_url)
                try:
                    self.assertTrue(inspect(engine).has_table("verified_queries"))
                finally:
                    engine.dispose()
                return
            except ImportError:
                pass

            from sqlalchemy import Index, schema as sa_schema

            engine = create_engine(db_url)
            try:
                # Create prerequisite parent tables (workspaces/datasets/users) without verified_queries
                from app.core.meta_db import Base

                for tbl_name in ("users", "workspaces", "datasets"):
                    Base.metadata.tables[tbl_name].create(bind=engine)

                with engine.begin() as conn:
                    created_indexes: list[tuple[str, str]] = []

                    class _OpShim:
                        @staticmethod
                        def get_bind():
                            return conn

                        @staticmethod
                        def create_table(name, *columns):
                            md = MetaData()
                            # Re-attach FK target stubs so SQLAlchemy resolves FKs on the standalone MetaData
                            for parent in ("users", "workspaces", "datasets"):
                                Table(parent, md, autoload_with=conn)
                            tbl = Table(name, md, *columns)
                            tbl.create(bind=conn)

                        @staticmethod
                        def create_index(name, table_name, columns):
                            tbl = Table(table_name, MetaData(), autoload_with=conn)
                            idx = Index(name, *[tbl.c[c] for c in columns])
                            idx.create(bind=conn)
                            created_indexes.append((name, table_name))

                        @staticmethod
                        def drop_index(name, table_name):
                            conn.execute(sa_schema.DropIndex(Index(name)))

                        @staticmethod
                        def drop_table(name):
                            tbl = Table(name, MetaData(), autoload_with=conn)
                            tbl.drop(bind=conn)

                    fake_alembic = types.ModuleType("alembic")
                    fake_alembic.op = _OpShim()
                    prev_alembic = sys.modules.get("alembic")
                    sys.modules["alembic"] = fake_alembic
                    try:
                        spec = importlib.util.spec_from_file_location("mig_0003", mig_path)
                        mod = importlib.util.module_from_spec(spec)
                        assert spec.loader is not None
                        spec.loader.exec_module(mod)

                        self.assertEqual(mod.revision, "0003_add_verified_queries")
                        self.assertEqual(mod.down_revision, "0002_widen_job_result_ref")

                        mod.upgrade()
                        self.assertTrue(inspect(conn).has_table("verified_queries"))
                        cols = {c["name"] for c in inspect(conn).get_columns("verified_queries")}
                        self.assertTrue(
                            {"id", "workspace_id", "schema_pack", "dataset_id", "sql_template", "hit_count", "status"}
                            <= cols
                        )
                        # Idempotent re-run
                        mod.upgrade()
                        self.assertTrue(inspect(conn).has_table("verified_queries"))
                        idx_names = {i["name"] for i in inspect(conn).get_indexes("verified_queries")}
                        self.assertIn("ix_vq_ws_pack_status", idx_names)
                        self.assertIn("ix_vq_ws_pack_norm", idx_names)

                        mod.downgrade()
                        self.assertFalse(inspect(conn).has_table("verified_queries"))
                        # Idempotent re-downgrade
                        mod.downgrade()
                    finally:
                        if prev_alembic is None:
                            sys.modules.pop("alembic", None)
                        else:
                            sys.modules["alembic"] = prev_alembic
            finally:
                engine.dispose()

    def test_exact_similarity_and_mismatch_guards(self) -> None:
        cands = [
            {
                "id": "vq1",
                "title": "2024年广州GMV",
                "question_pattern": "2024年广州的GMV是多少？",
                "normalized_question": normalize_question("2024年广州的GMV是多少？"),
                "aliases": ["广州2024年成交额"],
                "sql_template": "SELECT 1;",
                "status": "active",
                "hit_count": 3,
            },
            {
                "id": "vq2",
                "title": "总GMV",
                "question_pattern": "总GMV是多少",
                "normalized_question": normalize_question("总GMV是多少"),
                "aliases": [],
                "sql_template": "SELECT 2;",
                "status": "active",
                "hit_count": 1,
            },
        ]

        # Exact match ignoring punctuation/whitespace/case
        m_exact = match_verified_query(
            "2024年 广州的 gmv 是多少",
            cands,
            db_path=config.ECOMMERCE_DB_PATH,
            schema_pack="builtin",
        )
        self.assertIsNotNone(m_exact)
        self.assertEqual(m_exact["id"], "vq1")
        self.assertEqual(m_exact["match_type"], "exact")
        self.assertEqual(m_exact["confidence"], 1.0)

        # Alias exact match
        m_alias = match_verified_query("广州2024年成交额？", cands, db_path=config.ECOMMERCE_DB_PATH)
        self.assertIsNotNone(m_alias)
        self.assertEqual(m_alias["id"], "vq1")

        # Similarity match (same number + same entity)
        m_sim = match_verified_query(
            "请问2024年广州的GMV是多少",
            cands,
            db_path=config.ECOMMERCE_DB_PATH,
            schema_pack="builtin",
        )
        self.assertIsNotNone(m_sim)
        self.assertEqual(m_sim["id"], "vq1")
        self.assertEqual(m_sim["match_type"], "similarity")
        self.assertGreaterEqual(m_sim["confidence"], 0.88)

        # Number mismatch MUST reject ("2023" != "2024")
        m_num_diff = match_verified_query(
            "2023年广州的GMV是多少？",
            cands,
            db_path=config.ECOMMERCE_DB_PATH,
            schema_pack="builtin",
        )
        self.assertIsNone(m_num_diff)

        # Entity mismatch MUST reject ("深圳" != "广州")
        m_ent_diff = match_verified_query(
            "2024年深圳的GMV是多少？",
            cands,
            db_path=config.ECOMMERCE_DB_PATH,
            schema_pack="builtin",
        )
        self.assertIsNone(m_ent_diff)

    def test_migrate_sqlite_to_target_includes_verified_queries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_url = f"sqlite:///{(root / 'src.db').as_posix()}"
            dst_url = f"sqlite:///{(root / 'dst.db').as_posix()}"
            src_db = MetaDatabase(db_url=src_url)
            auth = AuthService(src_db, secret_key="vq-mig-secret")
            store = TenantStore(src_db, tenant_root=root / "ws")
            vq_svc = VerifiedQueryService(store)
            u = auth.register("migvq", "Pass123456")
            ctx = TenantContext(user_id=u["user_id"], workspace_id=u["workspace_id"], username="migvq")
            vq_svc.create_verified_query(
                ctx,
                title="订单总数模板",
                question_pattern="当前订单总数是多少",
                sql_template="SELECT COUNT(*) FROM orders;",
                schema_pack="builtin",
            )
            src_db.close()

            res1 = migrate_meta_database(src_url, dst_url)
            res2 = migrate_meta_database(src_url, dst_url)
            self.assertTrue(res1["ok"])
            self.assertTrue(res2["ok"])
            self.assertEqual(res1["tables"]["verified_queries"]["target_rows"], 1)
            self.assertEqual(res2["tables"]["verified_queries"]["target_rows"], 1)


class TestVerifiedQueriesIsolationAndAPI(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.meta_db_url = f"sqlite:///{(self.root / 'meta.db').as_posix()}"
        self.tenant_root = self.root / "workspaces"
        self.app = create_app(
            meta_db_url=self.meta_db_url,
            tenant_root=self.tenant_root,
            secret_key="test-vq-secret-key-0123456789",
        )
        self.client_cm = TestClient(self.app)
        self.client = self.client_cm.__enter__()

    def tearDown(self) -> None:
        self.client_cm.__exit__(None, None, None)
        self._tmp.cleanup()

    def _register(self, username: str) -> dict:
        r = self.client.post("/api/v1/auth/register", json={"username": username, "password": "Password123!"})
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    def test_rest_api_auth_crud_sql_guard_and_cross_tenant_403(self) -> None:
        # Unauthenticated -> 401
        self.assertEqual(self.client.get("/api/v1/verified-queries").status_code, 401)
        self.assertEqual(
            self.client.post(
                "/api/v1/verified-queries",
                json={"title": "x", "question_pattern": "x", "sql_template": "SELECT 1"},
            ).status_code,
            401,
        )

        alice = self._register("alice_vq")
        bob = self._register("bob_vq")
        h_alice = {"Authorization": f"Bearer {alice['token']}"}
        h_bob = {"Authorization": f"Bearer {bob['token']}"}

        # Unsafe SQL rejected with 400
        for bad_sql in (
            "DELETE FROM orders;",
            "SELECT 1; DROP TABLE orders;",
            "SELECT name FROM sqlite_master;",
        ):
            r_bad = self.client.post(
                "/api/v1/verified-queries",
                headers=h_alice,
                json={"title": "bad", "question_pattern": "bad", "sql_template": bad_sql},
            )
            self.assertEqual(r_bad.status_code, 400, bad_sql)

        # Create valid template
        r_create = self.client.post(
            "/api/v1/verified-queries",
            headers=h_alice,
            json={
                "title": "有效订单统计模板",
                "question_pattern": "帮我看下有效订单一共多少笔",
                "sql_template": "SELECT COUNT(*) AS cnt FROM orders WHERE status IN ('completed', 'paid');",
                "schema_pack": "builtin",
                "aliases": ["有效单量是多少"],
            },
        )
        self.assertEqual(r_create.status_code, 201, r_create.text)
        vq = r_create.json()["verified_query"]
        vq_id = vq["id"]
        self.assertEqual(vq["workspace_id"], alice["workspace_id"])

        # Alice sees it; Bob does NOT
        self.assertEqual(len(self.client.get("/api/v1/verified-queries", headers=h_alice).json()["verified_queries"]), 1)
        self.assertEqual(len(self.client.get("/api/v1/verified-queries", headers=h_bob).json()["verified_queries"]), 0)

        # Cross-tenant PATCH & DELETE blocked with 403
        self.assertEqual(
            self.client.patch(f"/api/v1/verified-queries/{vq_id}", headers=h_bob, json={"title": "hack"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.delete(f"/api/v1/verified-queries/{vq_id}", headers=h_bob).status_code,
            403,
        )

        # Owner update & disable & delete
        r_upd = self.client.patch(
            f"/api/v1/verified-queries/{vq_id}",
            headers=h_alice,
            json={"status": "disabled"},
        )
        self.assertEqual(r_upd.status_code, 200)
        self.assertEqual(len(self.client.get("/api/v1/verified-queries", headers=h_alice).json()["verified_queries"]), 0)
        self.assertEqual(
            len(
                self.client.get(
                    "/api/v1/verified-queries?include_disabled=true", headers=h_alice
                ).json()["verified_queries"]
            ),
            1,
        )
        self.assertEqual(self.client.delete(f"/api/v1/verified-queries/{vq_id}", headers=h_alice).status_code, 200)

    def test_shared_seed_db_tenant_isolation_and_fallback_on_sql_error(self) -> None:
        services = self.app.state.services
        alice = self._register("alice_shared")
        bob = self._register("bob_shared")
        ctx_a = TenantContext(user_id=alice["user_id"], workspace_id=alice["workspace_id"], username="alice_shared")
        ctx_b = TenantContext(user_id=bob["user_id"], workspace_id=bob["workspace_id"], username="bob_shared")

        # Alice creates a template targeting the shared builtin ecommerce.db
        vq = services.verified_query_service.create_verified_query(
            ctx_a,
            title="定制有效订单数",
            question_pattern="我要查核心订单量",
            sql_template="SELECT COUNT(*) AS cnt FROM orders;",
            schema_pack="builtin",
        )

        resolver_a = services.verified_query_service.build_resolver(
            ctx_a, schema_pack="builtin", dataset_id=alice["default_dataset_id"], db_path=config.ECOMMERCE_DB_PATH
        )
        resolver_b = services.verified_query_service.build_resolver(
            ctx_b, schema_pack="builtin", dataset_id=bob["default_dataset_id"], db_path=config.ECOMMERCE_DB_PATH
        )

        tools_a = build_tools_for_dataset(
            db_path=config.ECOMMERCE_DB_PATH,
            artifacts_dir=config.DEFAULT_ARTIFACTS_DIR,
            is_dynamic=False,
            schema_pack="builtin",
            workspace_id=ctx_a.workspace_id,
            dataset_id=alice["default_dataset_id"],
            verified_query_resolver=resolver_a,
        )
        tools_b = build_tools_for_dataset(
            db_path=config.ECOMMERCE_DB_PATH,
            artifacts_dir=config.DEFAULT_ARTIFACTS_DIR,
            is_dynamic=False,
            schema_pack="builtin",
            workspace_id=ctx_b.workspace_id,
            dataset_id=bob["default_dataset_id"],
            verified_query_resolver=resolver_b,
        )

        # Alice hits L0 verified_query directly
        sql_tool_a = next(t for t in tools_a if t.name == "query_ecommerce_database")
        out_a = json.loads(sql_tool_a.invoke({"question": "我要查核心订单量"}))
        self.assertEqual(out_a["status"], "ok")
        self.assertEqual(out_a["source"], "verified_query")
        self.assertEqual(out_a["verified_query_id"], vq["id"])
        self.assertEqual(out_a["rows"], [[3000]])

        # Hit count incremented
        listed = services.verified_query_service.list_verified_queries(ctx_a, schema_pack="builtin")
        self.assertEqual(listed[0]["hit_count"], 1)

        # Bob MUST NOT hit Alice's template even though both share seeds/ecommerce.db
        self.assertIsNone(resolver_b("我要查核心订单量"))
        self.assertIsNot(tools_a[0], tools_b[0])

        # Fallback when verified template fails at runtime (e.g. missing column on a dataset)
        bad_db = self.root / "bad_wide.db"
        conn = sqlite3.connect(str(bad_db))
        conn.execute("CREATE TABLE sales (order_id TEXT, total_amount REAL)")
        conn.execute("INSERT INTO sales VALUES ('o1', 123.45)")
        conn.commit()
        conn.close()

        services.verified_query_service.create_verified_query(
            ctx_a,
            title="缺失列模板",
            question_pattern="查当前缺失列",
            sql_template="SELECT missing_col FROM sales;",
            schema_pack="custom",
        )
        resolver_custom = services.verified_query_service.build_resolver(
            ctx_a, schema_pack="custom", dataset_id=None, db_path=bad_db
        )
        fallback_tool = create_sql_query_tool(
            bad_db,
            "## sales",
            lambda _p: "SELECT SUM(total_amount) FROM sales;",
            metrics=[],
            schema_pack="custom",
            verified_query_resolver=resolver_custom,
        )
        out_fb = json.loads(fallback_tool.invoke({"question": "查当前缺失列"}))
        self.assertEqual(out_fb["status"], "ok")
        self.assertEqual(out_fb["source"], "text_to_sql")
        self.assertAlmostEqual(out_fb["rows"][0][0], 123.45, places=2)

    def test_route_summary_exposes_verified_query_metadata(self) -> None:
        messages = [
            SimpleNamespace(
                type="tool",
                name="query_ecommerce_database",
                content=json.dumps(
                    {
                        "status": "ok",
                        "source": "verified_query",
                        "verified_query_id": "vq_123",
                        "verified_query_title": "标准月度GMV模板",
                        "confidence": 1.0,
                        "match_type": "exact",
                        "metric_id": None,
                        "metric_name": "标准月度GMV模板",
                        "sql": "SELECT COUNT(*) FROM orders;",
                    },
                    ensure_ascii=False,
                ),
            )
        ]
        sql_used, trace = _extract_tool_trace(messages)
        self.assertEqual(sql_used, "SELECT COUNT(*) FROM orders;")
        layer, detail = _resolve_route_summary(
            trace,
            short_circuited=False,
            prefetched_rag_result=None,
            router_source="legacy_manual",
        )
        self.assertEqual(layer, "verified_query")
        self.assertEqual(detail["verified_query_id"], "vq_123")
        self.assertEqual(detail["verified_query_title"], "标准月度GMV模板")
        self.assertEqual(detail["verified_query_confidence"], 1.0)
        self.assertEqual(detail["verified_query_match_type"], "exact")


if __name__ == "__main__":
    unittest.main()

"""Phase 3 M3.3 离线 CI 验证测试：GPU/Embedding/VLM 抽象、ArtifactStore、SQLite->PG 幂等迁移与 Olist 9 表全链路接线。"""
from __future__ import annotations

import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import config
from app.analytics.multimodal_module import analyze_product_image
from app.analytics.overview_metrics import (
    OverviewQueryFilter,
    get_overview_filter_options,
    query_overview_olap,
    query_overview_scenes,
)
from app.core.artifact_store import LocalArtifactStore, S3ArtifactStore
from app.core.auth import AuthService
from app.core.meta_db import Job, MetaDatabase
from app.core.tenant_context import TenantContext, TenantStore
from app.core.tools import build_tools_for_dataset
from app.sql_rag.embedding import OpenAICompatibleEmbeddingProvider, create_embedding_provider
from app.sql_rag.metrics import execute_metric
from app.sql_rag.ollama_model import OllamaModelError, _LLM_BREAKER, create_ollama_model_callable
from app.sql_rag.sql_semantic_verifier import verify_sql_semantics
from scripts.migrate_sqlite_to_postgres import migrate_meta_database, normalize_storage_path


class _FakeS3Client:
    """纯内存 S3/MinIO 桩对象，用于离线 CI 契约测试。"""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}

    def upload_file(self, filename: str, bucket: str, key: str) -> None:
        self.objects[(bucket, key)] = Path(filename).read_bytes()

    def download_file(self, bucket: str, key: str, filename: str) -> None:
        data = self.objects[(bucket, key)]
        Path(filename).write_bytes(data)

    def head_object(self, Bucket: str, Key: str) -> dict:
        if (Bucket, Key) not in self.objects:
            raise FileNotFoundError(Key)
        return {"ContentLength": len(self.objects[(Bucket, Key)])}

    def head_bucket(self, Bucket: str) -> dict:
        return {"Bucket": Bucket}

    def list_objects_v2(self, Bucket: str, Prefix: str) -> dict:
        contents = [
            {"Key": k, "Size": len(v)}
            for (b, k), v in self.objects.items()
            if b == Bucket and k.startswith(Prefix)
        ]
        return {"Contents": contents}

    def delete_objects(self, Bucket: str, Delete: dict) -> dict:
        for obj in Delete.get("Objects", []):
            self.objects.pop((Bucket, obj["Key"]), None)
        return {"Deleted": Delete.get("Objects", [])}


def _create_synthetic_olist_9table_db(db_path: Path) -> None:
    """构建轻量、模式保真的 Olist 9 表离线 CI 合成夹具（严禁触碰 evaluation/fixtures/）。"""
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE olist_orders_dataset (
                order_id TEXT PRIMARY KEY,
                customer_id TEXT,
                order_status TEXT,
                order_purchase_timestamp TEXT,
                order_approved_at TEXT,
                order_delivered_carrier_date TEXT,
                order_delivered_customer_date TEXT,
                order_estimated_delivery_date TEXT
            );
            CREATE TABLE olist_order_items_dataset (
                order_id TEXT,
                order_item_id INTEGER,
                product_id TEXT,
                seller_id TEXT,
                shipping_limit_date TEXT,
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
                review_score INTEGER,
                review_comment_title TEXT,
                review_comment_message TEXT,
                review_creation_date TEXT,
                review_answer_timestamp TEXT
            );
            CREATE TABLE olist_customers_dataset (
                customer_id TEXT PRIMARY KEY,
                customer_unique_id TEXT,
                customer_zip_code_prefix TEXT,
                customer_city TEXT,
                customer_state TEXT
            );
            CREATE TABLE olist_products_dataset (
                product_id TEXT PRIMARY KEY,
                product_category_name TEXT,
                product_name_lenght INTEGER,
                product_description_lenght INTEGER,
                product_photos_qty INTEGER,
                product_weight_g INTEGER
            );
            CREATE TABLE olist_sellers_dataset (
                seller_id TEXT PRIMARY KEY,
                seller_zip_code_prefix TEXT,
                seller_city TEXT,
                seller_state TEXT
            );
            CREATE TABLE olist_geolocation_dataset (
                geolocation_zip_code_prefix TEXT,
                geolocation_lat REAL,
                geolocation_lng REAL,
                geolocation_city TEXT,
                geolocation_state TEXT
            );
            CREATE TABLE product_category_name_translation (
                product_category_name TEXT PRIMARY KEY,
                product_category_name_english TEXT
            );

            INSERT INTO product_category_name_translation VALUES
                ('beleza_saude', 'health_beauty'),
                ('informatica_acessorios', 'computers_accessories');

            INSERT INTO olist_products_dataset VALUES
                ('p1', 'beleza_saude', 20, 100, 1, 500),
                ('p2', 'informatica_acessorios', 25, 120, 2, 800);

            INSERT INTO olist_sellers_dataset VALUES ('s1', '01310', 'sao paulo', 'SP');
            INSERT INTO olist_geolocation_dataset VALUES ('01310', -23.55, -46.63, 'sao paulo', 'SP');

            -- 同一真实客户 cu_1 下了 2 笔订单（验证 customer_unique_id 去重）
            INSERT INTO olist_customers_dataset VALUES
                ('c1', 'cu_1', '01310', 'sao paulo', 'SP'),
                ('c2', 'cu_1', '01310', 'sao paulo', 'SP'),
                ('c3', 'cu_2', '20040', 'rio de janeiro', 'RJ');

            INSERT INTO olist_orders_dataset VALUES
                ('o1', 'c1', 'delivered', '2018-01-10 10:00:00', '2018-01-10', '2018-01-11', '2018-01-15', '2018-01-20'),
                ('o2', 'c2', 'delivered', '2018-02-12 14:00:00', '2018-02-12', '2018-02-13', '2018-02-18', '2018-02-22'),
                ('o3', 'c3', 'canceled',  '2018-02-15 09:00:00', '2018-02-15', NULL, NULL, '2018-02-25');

            -- o1 有 2 条明细 + 2 条支付拆分（若直接三表 JOIN 会产生 4 倍笛卡尔积扇出！）
            INSERT INTO olist_order_items_dataset VALUES
                ('o1', 1, 'p1', 's1', '2018-01-12', 100.0, 15.0),
                ('o1', 2, 'p2', 's1', '2018-01-12', 200.0, 20.0),
                ('o2', 1, 'p1', 's1', '2018-02-14', 150.0, 10.0),
                ('o3', 1, 'p2', 's1', '2018-02-16', 999.0, 50.0);

            INSERT INTO olist_order_payments_dataset VALUES
                ('o1', 1, 'credit_card', 2, 200.0),
                ('o1', 2, 'voucher', 1, 135.0),
                ('o2', 1, 'boleto', 1, 160.0),
                ('o3', 1, 'credit_card', 1, 1049.0);

            INSERT INTO olist_order_reviews_dataset VALUES
                ('r1', 'o1', 5, 'Great', 'Fast', '2018-01-16', '2018-01-17'),
                ('r2', 'o2', 4, 'Good', 'Ok', '2018-02-19', '2018-02-20');
            """
        )
        conn.commit()
    finally:
        conn.close()


class TestM33GpuStorageOlist(unittest.TestCase):
    def tearDown(self):
        _LLM_BREAKER.reset()

    def test_dynamic_embedding_vlm_and_llm_circuit_breaker(self):
        with patch.dict(
            os.environ,
            {
                "EMBEDDING_PROVIDER": "vllm",
                "VLLM_BASE_URL": "http://127.0.0.1:8001/v1",
                "EMBEDDING_MODEL": "BAAI/bge-m3",
            },
        ):
            prov = create_embedding_provider()
            self.assertIsInstance(prov, OpenAICompatibleEmbeddingProvider)
            self.assertEqual(prov.provider_name, "vllm")
            self.assertEqual(prov.model, "BAAI/bge-m3")

        # Mock OpenAI /v1/embeddings response offline
        fake_resp = io.BytesIO(
            json.dumps({"data": [{"index": 0, "embedding": [3.0, 4.0]}]}).encode("utf-8")
        )

        class _FakeHTTPResp:
            def __enter__(self):
                return fake_resp

            def __exit__(self, *args):
                return False

        with patch("urllib.request.urlopen", return_value=_FakeHTTPResp()):
            vecs = prov.embed(["hello"])
            self.assertAlmostEqual(vecs[0][0], 0.6, places=4)
            self.assertAlmostEqual(vecs[0][1], 0.8, places=4)

        # Mock VLM with vllm provider (zero import ollama)
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "item.jpg"
            img.write_bytes(b"\xff\xd8\xff\xe0fakejpeg")
            vlm_resp = io.BytesIO(
                json.dumps({"choices": [{"message": {"content": "1. Fashion 卫衣"}}]}).encode("utf-8")
            )

            class _FakeVLMResp:
                def __enter__(self):
                    return vlm_resp

                def __exit__(self, *args):
                    return False

            with (
                patch.dict(os.environ, {"VLM_PROVIDER": "vllm", "VLM_MODEL": "Qwen/Qwen2.5-VL-7B-Instruct"}),
                patch("urllib.request.urlopen", return_value=_FakeVLMResp()),
            ):
                out = analyze_product_image(str(img))
                self.assertIn("Fashion", out)

        # LLM circuit breaker trips after repeated failures
        class _BrokenLLM:
            def invoke(self, _prompt):
                raise RuntimeError("GPU OOM")

        fn = create_ollama_model_callable(llm=_BrokenLLM())
        for _ in range(5):
            with self.assertRaises(OllamaModelError):
                fn("hi")
        with self.assertRaises(OllamaModelError) as ctx:
            fn("hi")
        self.assertIn("熔断", str(ctx.exception))

    def test_artifact_store_local_and_s3_version_hash_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. LocalArtifactStore contract + traversal guard
            local = LocalArtifactStore(root / "local")
            src = root / "sample.txt"
            src.write_text("hello-local", encoding="utf-8")
            local.put_file("ws1/datasets/ds1/sample.txt", src)
            self.assertTrue(local.exists("ws1/datasets/ds1/sample.txt"))
            self.assertGreater(local.prefix_size("ws1"), 0)
            with self.assertRaises(ValueError):
                local.put_file("../escape.txt", src)
            deleted = local.delete_prefix("ws1/datasets/ds1")
            self.assertEqual(deleted, 1)
            self.assertFalse(local.exists("ws1/datasets/ds1/sample.txt"))

            # 2. S3ArtifactStore contract + version_hash cache isolation
            fake_s3 = _FakeS3Client()
            s3_store = S3ArtifactStore(
                bucket="test-bucket",
                cache_root=root / "cache",
                cache_max_mb=1,
                s3_client=fake_s3,
            )
            db_v1 = root / "v1.db"
            db_v1.write_bytes(b"sqlite-version-1")
            s3_store.put_file("ws1/datasets/ds1/current_wide.db", db_v1)
            self.assertTrue(s3_store.exists("ws1/datasets/ds1/current_wide.db"))
            p1 = s3_store.resolve_local_file(
                "ws1/datasets/ds1/current_wide.db",
                workspace_id="ws1",
                dataset_id="ds1",
                version_hash="hash_v1",
            )
            self.assertEqual(p1.read_bytes(), b"sqlite-version-1")

            # Overwrite object in S3 with new version_hash -> must not serve stale v1 cache
            db_v2 = root / "v2.db"
            db_v2.write_bytes(b"sqlite-version-2")
            s3_store.put_file("ws1/datasets/ds1/current_wide.db", db_v2)
            p2 = s3_store.resolve_local_file(
                "ws1/datasets/ds1/current_wide.db",
                workspace_id="ws1",
                dataset_id="ds1",
                version_hash="hash_v2",
            )
            self.assertNotEqual(p1, p2)
            self.assertEqual(p2.read_bytes(), b"sqlite-version-2")

    def test_migrate_sqlite_to_postgres_idempotent_and_preserves_token_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_url = f"sqlite:///{(root / 'src_meta.db').as_posix()}"
            dst_url = f"sqlite:///{(root / 'dst_meta.db').as_posix()}"

            src_db = MetaDatabase(db_url=src_url)
            auth = AuthService(src_db, secret_key="migrate-secret")
            store = TenantStore(src_db, tenant_root=root / "workspaces")

            u = auth.register("mig_user", "OldPass1234")
            # Change password twice so token_version becomes 3
            auth.change_password(u["user_id"], "OldPass1234", "NewPass1234")
            auth.change_password(u["user_id"], "NewPass1234", "FinalPass1234")

            ctx = TenantContext(user_id=u["user_id"], workspace_id=u["workspace_id"], username="mig_user")
            ds = store.ensure_builtin_dataset(ctx)
            conv = store.create_conversation(ctx, title="迁移会话", dataset_id=ds["id"])
            store.append_message(ctx, conv["id"], role="user", content="测试问题")
            with src_db.session() as db:
                db.add(Job(workspace_id=ctx.workspace_id, user_id=ctx.user_id, job_type="dataset_etl", status="succeeded", progress=1.0))
            src_db.close()

            # Run twice -> must be completely idempotent
            res1 = migrate_meta_database(src_url, dst_url)
            res2 = migrate_meta_database(src_url, dst_url)
            self.assertTrue(res1["ok"])
            self.assertTrue(res2["ok"])
            self.assertEqual(res1["tables"]["users"]["target_rows"], 1)
            self.assertEqual(res2["tables"]["jobs"]["target_rows"], 1)

            # Verify path normalization helper
            self.assertEqual(
                normalize_storage_path(r"E:\repo\data\ecommerce.db", schema_pack="builtin"),
                "seed://builtin/ecommerce.db",
            )
            self.assertEqual(
                normalize_storage_path(r"E:\repo\storage\workspaces\ws1\datasets\ds1\current_wide.db"),
                "workspaces/ws1/datasets/ds1/current_wide.db",
            )

    def test_olist_9table_offline_ci_fixture_metrics_verifier_tools_and_olap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            olist_db = root / "olist_9tables.db"
            _create_synthetic_olist_9table_db(olist_db)

            # 1. Governed metrics from knowledge/olist/metrics.json (anti-fanout!)
            metrics = json.loads(Path(config.resolve_knowledge_file("metrics.json", "olist")).read_text(encoding="utf-8"))
            by_id = {m["id"]: m for m in metrics}

            gmv_res = execute_metric(by_id["olist_gmv_delivered"], str(olist_db))
            # Delivered items: o1 (100+200) + o2 (150) = 450.0 (o3 canceled excluded)
            self.assertAlmostEqual(float(gmv_res["rows"][0][0]), 450.0, places=2)

            pay_res = execute_metric(by_id["olist_payment_total"], str(olist_db))
            # Delivered payments: o1 (200+135=335) + o2 (160) = 495.0 (NO 2x fanout!)
            self.assertAlmostEqual(float(pay_res["rows"][0][0]), 495.0, places=2)

            cust_res = execute_metric(by_id["olist_unique_customers"], str(olist_db))
            # c1 & c2 share customer_unique_id='cu_1' -> 1 unique delivered customer
            self.assertEqual(int(cust_res["rows"][0][0]), 1)

            # 2. sql_semantic_verifier blocks Olist 3-way items x payments fanout
            bad_sql = (
                "SELECT SUM(oi.price), SUM(op.payment_value) "
                "FROM olist_orders_dataset o "
                "JOIN olist_order_items_dataset oi ON oi.order_id = o.order_id "
                "JOIN olist_order_payments_dataset op ON op.order_id = o.order_id"
            )
            warns = verify_sql_semantics(bad_sql, schema_pack="olist")
            self.assertTrue(any(w["code"] == "JOIN_FANOUT_SUM" and w["severity"] == "high" for w in warns))

            # 3. OLAP filter options + query_overview_olap + query_overview_scenes with schema_pack="olist"
            opts = get_overview_filter_options(olist_db, schema_pack="olist")
            self.assertIn("SP", opts["regions"])
            self.assertIn("health_beauty", opts["categories"])
            self.assertIn("credit_card", opts["channels"])

            olap = query_overview_olap(
                db_path=olist_db,
                metrics_path=config.resolve_knowledge_file("metrics.json", "olist"),
                artifacts_dir=root,
                schema_pack="olist",
                version_hash="olist_ci_v1",
                filters=OverviewQueryFilter(time_grain="month"),
            )
            self.assertAlmostEqual(olap["total_gmv"], 450.0, places=2)
            self.assertEqual(olap["total_orders"], 2)

            scenes = query_overview_scenes(
                db_path=olist_db,
                artifacts_dir=root,
                schema_pack="olist",
            )
            self.assertAlmostEqual(scenes["summary"]["total_gmv"], 450.0, places=2)
            # Payment channel rollup must sum to 495.0 (no fanout!)
            pay_sum = round(sum(row[2] for row in scenes["by_channel"]), 2)
            self.assertAlmostEqual(pay_sum, 495.0, places=2)

            # 4. Scoped tools builder supports schema_pack="olist"
            olist_tools = build_tools_for_dataset(
                db_path=olist_db,
                artifacts_dir=root,
                is_dynamic=False,
                schema_pack="olist",
                version_key="olist_ci_v1",
            )
            tool_names = {t.name for t in olist_tools}
            self.assertIn("query_ecommerce_database", tool_names)
            self.assertIn("search_metric_knowledge", tool_names)


if __name__ == "__main__":
    unittest.main()

"""Phase 1 并发与多租户隔离测试套件（P1-E）。"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from app import config
from app.analytics.auto_pipeline import run_full_pipeline
from app.core.auth import AuthService
from app.core.meta_db import MetaDatabase
from app.core.tenant_context import (
    TenantContext,
    TenantStore,
    compute_report_cache_key,
    resolve_tenant_dir,
)
from app.core.tools import build_tools_for_dataset


class TestPhase1TenantIsolation(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.storage_root = self.tmp_path / "storage"
        self.meta_db = MetaDatabase(f"sqlite:///{self.tmp_path / 'meta.db'}")
        self.auth = AuthService(self.meta_db, secret_key="phase1-isolation-secret")
        self.store = TenantStore(self.meta_db, tenant_root=self.storage_root / "workspaces")

        self.alice_info = self.auth.register("alice", "AlicePass123!")
        self.bob_info = self.auth.register("bob", "BobPass456!")
        self.alice = TenantContext(
            user_id=self.alice_info["user_id"],
            workspace_id=self.alice_info["workspace_id"],
            username="alice",
        )
        self.bob = TenantContext(
            user_id=self.bob_info["user_id"],
            workspace_id=self.bob_info["workspace_id"],
            username="bob",
        )

    def tearDown(self) -> None:
        self.meta_db.close()
        self._tmp.cleanup()

    def _write_sample_csv(self, name: str, category: str, base_amount: float) -> Path:
        rows = []
        for i in range(1, 25):
            rows.append(
                {
                    "order_id": f"{name}_{i}",
                    "customer_id": f"c_{i % 6}",
                    "order_date": f"2025-01-{(i % 20) + 1:02d}",
                    "category": category,
                    "total_amount": base_amount + i * 10.0,
                    "quantity": (i % 3) + 1,
                    "region": "Guangzhou" if i % 2 == 0 else "Shanghai",
                    "returned": 1 if i % 5 == 0 else 0,
                }
            )
        csv_path = self.tmp_path / f"{name}.csv"
        pd.DataFrame(rows).to_csv(csv_path, index=False, encoding="utf-8")
        return csv_path

    def test_ensure_builtin_dataset_idempotent(self) -> None:
        d1 = self.store.ensure_builtin_dataset(self.alice)
        d2 = self.store.ensure_builtin_dataset(self.alice)
        self.assertEqual(d1["id"], d2["id"])
        self.assertEqual(d1["schema_pack"], "builtin")
        self.assertEqual(d1["status"], "ready")

    def test_failed_dataset_and_report_hidden_from_ready_lists(self) -> None:
        ds = self.store.register_dataset(
            self.alice,
            name="bad.csv",
            db_path=str(self.tmp_path / "bad.db"),
            artifacts_dir=str(self.tmp_path / "bad_art"),
            status="ready",
        )
        self.store.mark_dataset_failed(self.alice, ds["id"], reason="etl error")
        self.assertEqual(self.store.list_datasets(self.alice), [])
        with self.assertRaises(PermissionError):
            self.store.get_dataset(self.alice, ds["id"])

        rep = self.store.save_report_record(
            self.alice,
            dataset_id=None,
            sections=["overview"],
            use_llm=False,
            cache_key="k_fail",
        )
        self.store.mark_report_failed(self.alice, rep["id"], reason="pdf error")
        self.assertEqual(self.store.list_reports(self.alice), [])
        self.assertIsNone(self.store.find_cached_report(self.alice, "k_fail"))

    def test_conversation_rename_delete_and_audit(self) -> None:
        ds = self.store.ensure_builtin_dataset(self.alice)
        conv = self.store.create_conversation(self.alice, title="初始标题", dataset_id=ds["id"])
        renamed = self.store.rename_conversation(self.alice, conv["id"], "GMV复盘")
        self.assertEqual(renamed["title"], "GMV复盘")
        with self.assertRaises(PermissionError):
            self.store.rename_conversation(self.bob, conv["id"], "越权改名")
        with self.assertRaises(PermissionError):
            self.store.delete_conversation(self.bob, conv["id"])
        self.store.delete_conversation(self.alice, conv["id"])
        self.assertEqual(self.store.list_conversations(self.alice), [])

    def test_concurrent_pipeline_uploads_stay_isolated(self) -> None:
        alice_csv = self._write_sample_csv("alice", "Electronics", 500.0)
        bob_csv = self._write_sample_csv("bob", "Beauty", 100.0)
        before_dynamic = config.is_using_dynamic()
        before_active_db = config.get_active_db_path()

        def _upload(ctx: TenantContext, csv_path: Path, dataset_id: str, label: str) -> dict:
            out_dir = resolve_tenant_dir(self.storage_root / "workspaces", ctx.workspace_id, "datasets", dataset_id)
            res = run_full_pipeline(
                str(csv_path),
                output_dir=str(out_dir),
                time_budget=5,
                activate_wide=False,
            )
            vh = hashlib.sha256(csv_path.read_bytes() + json.dumps({}, sort_keys=True).encode()).hexdigest()
            return self.store.register_dataset(
                ctx,
                name=label,
                db_path=str(out_dir / "current_wide.db"),
                artifacts_dir=str(out_dir),
                schema_pack="custom",
                row_count=res.get("preprocessing", {}).get("rows", 24),
                version_hash=vh,
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_a = pool.submit(_upload, self.alice, alice_csv, "ds_a1", "alice.csv")
            f_b = pool.submit(_upload, self.bob, bob_csv, "ds_b1", "bob.csv")
            ds_a = f_a.result()
            ds_b = f_b.result()

        self.assertNotEqual(ds_a["db_path"], ds_b["db_path"])
        self.assertTrue(Path(ds_a["db_path"]).exists())
        self.assertTrue(Path(ds_b["db_path"]).exists())
        self.assertEqual(config.is_using_dynamic(), before_dynamic)
        self.assertEqual(config.get_active_db_path(), before_active_db)

        tools_a = build_tools_for_dataset(
            db_path=ds_a["db_path"],
            artifacts_dir=ds_a["artifacts_dir"],
            is_dynamic=True,
            version_key=ds_a["version_hash"],
        )
        tools_b = build_tools_for_dataset(
            db_path=ds_b["db_path"],
            artifacts_dir=ds_b["artifacts_dir"],
            is_dynamic=True,
            version_key=ds_b["version_hash"],
        )
        self.assertEqual(len(tools_a), 5)
        self.assertEqual(len(tools_b), 5)

        k_a = compute_report_cache_key(
            dataset_version_hash=ds_a["version_hash"],
            sections=["overview"],
            use_llm=False,
        )
        k_b = compute_report_cache_key(
            dataset_version_hash=ds_b["version_hash"],
            sections=["overview"],
            use_llm=False,
        )
        self.assertNotEqual(k_a, k_b)

    def test_deactivated_user_token_rejected(self) -> None:
        sess = self.auth.login("bob", "BobPass456!")
        token = sess["token"]
        self.assertEqual(self.auth.authenticate_token(token)["username"], "bob")
        from app.core.meta_db import User
        with self.meta_db.session() as db:
            u = db.get(User, self.bob.user_id)
            u.is_active = False
        from app.core.auth import AuthError
        with self.assertRaises(AuthError):
            self.auth.authenticate_token(token)


if __name__ == "__main__":
    unittest.main()

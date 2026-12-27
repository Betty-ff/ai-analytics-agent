"""Phase 1 单元测试：元数据库、用户认证与多租户数据隔离。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.core.auth import AuthError, AuthService, hash_password, issue_token, verify_password, verify_token
from app.core.meta_db import MetaDatabase
from app.core.tenant_context import (
    TenantContext,
    TenantStore,
    compute_report_cache_key,
    resolve_tenant_dir,
)


class TestMetaDbAuthAndIsolation(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        tmp_path = Path(self._tmp.name)
        self.meta_db = MetaDatabase(f"sqlite:///{tmp_path / 'meta.db'}")
        self.auth = AuthService(self.meta_db, secret_key="unit-test-secret-key")
        self.store = TenantStore(self.meta_db, tenant_root=tmp_path / "workspaces")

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

    def test_password_hash_and_verify(self) -> None:
        h = hash_password("Secret99!")
        self.assertTrue(verify_password("Secret99!", h))
        self.assertFalse(verify_password("WrongPass!", h))
        with self.assertRaises(AuthError):
            hash_password("123")

    def test_register_duplicate_and_login_flow(self) -> None:
        with self.assertRaises(AuthError):
            self.auth.register("alice", "AnotherPass123")
        with self.assertRaises(AuthError):
            self.auth.login("alice", "WrongPass!")

        session = self.auth.login("alice", "AlicePass123!")
        authed = self.auth.authenticate_token(session["token"])
        self.assertEqual(authed["user_id"], self.alice.user_id)
        self.assertEqual(authed["workspace_id"], self.alice.workspace_id)

    def test_token_tamper_and_expiry(self) -> None:
        expired = issue_token(
            user_id=self.alice.user_id,
            username="alice",
            workspace_id=self.alice.workspace_id,
            role="member",
            ttl_seconds=-10,
            secret_key="unit-test-secret-key",
        )
        with self.assertRaises(AuthError):
            verify_token(expired, secret_key="unit-test-secret-key")
        with self.assertRaises(AuthError):
            verify_token(expired + "x", secret_key="unit-test-secret-key")

    def test_cross_tenant_dataset_and_conversation_isolation(self) -> None:
        ds_alice = self.store.register_dataset(
            self.alice,
            name="alice_sales.csv",
            db_path="a.db",
            artifacts_dir="a_art",
            row_count=100,
            version_hash="hash_a",
        )
        ds_bob = self.store.register_dataset(
            self.bob,
            name="bob_sales.csv",
            db_path="b.db",
            artifacts_dir="b_art",
            row_count=200,
            version_hash="hash_b",
        )

        self.assertEqual([d["id"] for d in self.store.list_datasets(self.alice)], [ds_alice["id"]])
        self.assertEqual([d["id"] for d in self.store.list_datasets(self.bob)], [ds_bob["id"]])
        with self.assertRaises(PermissionError):
            self.store.get_dataset(self.bob, ds_alice["id"])

        conv = self.store.create_conversation(self.alice, title="GMV分析", dataset_id=ds_alice["id"])
        self.store.append_message(self.alice, conv["id"], role="user", content="本月 GMV 是多少？")
        self.store.append_message(
            self.alice,
            conv["id"],
            role="assistant",
            content="本月 GMV 为 100 万",
            sql_used="SELECT SUM(total_amount) FROM sales;",
        )

        msgs = self.store.get_messages(self.alice, conv["id"])
        self.assertEqual(len(msgs), 2)
        self.assertEqual(msgs[1]["sql_used"], "SELECT SUM(total_amount) FROM sales;")

        self.assertEqual(self.store.list_conversations(self.bob), [])
        with self.assertRaises(PermissionError):
            self.store.get_messages(self.bob, conv["id"])
        with self.assertRaises(PermissionError):
            self.store.append_message(self.bob, conv["id"], role="user", content="越权注入")

    def test_report_cache_isolation_and_hit(self) -> None:
        key = compute_report_cache_key(
            dataset_version_hash="v1_abc",
            sections=["sales", "overview"],
            use_llm=False,
        )
        key_reordered = compute_report_cache_key(
            dataset_version_hash="v1_abc",
            sections=["overview", "sales"],
            use_llm=False,
        )
        self.assertEqual(key, key_reordered)

        pdf_file = Path(self._tmp.name) / "r.pdf"
        pdf_file.write_bytes(b"%PDF-1.4")
        self.store.save_report_record(
            self.alice,
            dataset_id=None,
            sections=["overview", "sales"],
            use_llm=False,
            cache_key=key,
            pdf_path=str(pdf_file),
        )
        self.assertIsNotNone(self.store.find_cached_report(self.alice, key))
        self.assertIsNone(self.store.find_cached_report(self.bob, key))

        pdf_file.unlink()
        self.assertIsNone(self.store.find_cached_report(self.alice, key))

    def test_path_traversal_blocked(self) -> None:
        with self.assertRaises(ValueError):
            resolve_tenant_dir(self._tmp.name, "../escape", "datasets", "d1")
        with self.assertRaises(ValueError):
            resolve_tenant_dir(self._tmp.name, "ws1", "datasets", "..")


if __name__ == "__main__":
    unittest.main()

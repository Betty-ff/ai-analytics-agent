"""企业级会话治理与用户中心单元测试。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.core.auth import AuthError, AuthService
from app.core.meta_db import MetaDatabase
from app.core.tenant_context import TenantContext, TenantStore


class TestUserCenterAndConversations(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        tmp_path = Path(self._tmp.name)
        self.meta_db = MetaDatabase(f"sqlite:///{tmp_path / 'meta.db'}")
        self.auth = AuthService(self.meta_db, secret_key="uc-test-secret")
        self.store = TenantStore(self.meta_db, tenant_root=tmp_path / "workspaces")

        self.admin_info = self.auth.register("admin_user", "Admin1234", role="admin")
        self.alice_info = self.auth.register("alice_user", "Alice1234", role="member")
        self.alice = TenantContext(
            user_id=self.alice_info["user_id"],
            workspace_id=self.alice_info["workspace_id"],
            username="alice_user",
        )

    def tearDown(self) -> None:
        self.meta_db.close()
        self._tmp.cleanup()

    def test_reuse_empty_and_auto_title_on_first_message(self) -> None:
        c1 = self.store.create_conversation(self.alice, title="新对话", reuse_empty=True)
        c2 = self.store.create_conversation(self.alice, title="新对话", reuse_empty=True)
        self.assertEqual(c1["id"], c2["id"])
        self.assertTrue(c2["reused"])

        msg = self.store.append_message(self.alice, c1["id"], role="user", content="本月退货率最高的品类是哪一个？")
        self.assertIn("本月退货率最高的品类", msg["title"])

        # 有消息后再次点击新建，应创建新会话
        c3 = self.store.create_conversation(self.alice, title="新对话", reuse_empty=True)
        self.assertNotEqual(c1["id"], c3["id"])

    def test_conversation_quota_limit(self) -> None:
        self.store.create_conversation(self.alice, title="c1", max_conversations=2)
        c2 = self.store.create_conversation(self.alice, title="c2", max_conversations=2)
        with self.assertRaises(ValueError):
            self.store.create_conversation(self.alice, title="c3", max_conversations=2)
        self.store.delete_conversation(self.alice, c2["id"])
        c3 = self.store.create_conversation(self.alice, title="c3", max_conversations=2)
        self.assertEqual(c3["title"], "c3")

    def test_change_password_revokes_old_token(self) -> None:
        sess = self.auth.login("alice_user", "Alice1234")
        old_token = sess["token"]
        self.assertEqual(self.auth.authenticate_token(old_token)["username"], "alice_user")

        with self.assertRaises(AuthError):
            self.auth.change_password(self.alice.user_id, "WrongOld1", "NewPass123")
        with self.assertRaises(AuthError):
            self.auth.change_password(self.alice.user_id, "Alice1234", "onlyletters")

        res = self.auth.change_password(self.alice.user_id, "Alice1234", "NewPass123")
        new_token = res["token"]
        with self.assertRaises(AuthError):
            self.auth.authenticate_token(old_token)
        self.assertEqual(self.auth.authenticate_token(new_token)["username"], "alice_user")

    def test_revoke_all_sessions_invalidates_token(self) -> None:
        sess = self.auth.login("alice_user", "Alice1234")
        self.auth.revoke_all_sessions(self.alice.user_id)
        with self.assertRaises(AuthError):
            self.auth.authenticate_token(sess["token"])

    def test_profile_usage_audit_and_admin_rbac(self) -> None:
        prof = self.auth.update_profile(self.alice.user_id, display_name="张小爱", email="alice@example.com")
        self.assertEqual(prof["display_name"], "张小爱")

        self.store.ensure_builtin_dataset(self.alice)
        self.store.create_conversation(self.alice, title="测试会话")
        usage = self.store.get_workspace_usage(self.alice)
        self.assertEqual(usage["dataset_count"], 1)
        self.assertEqual(usage["conversation_count"], 1)
        self.assertEqual(usage["conversation_limit"], 50)

        logs = self.store.list_my_audit_logs(self.alice)
        actions = [l["action"] for l in logs]
        self.assertIn("user.profile_updated", actions)

        # 普通用户越权调管理员接口被拦截
        with self.assertRaises(AuthError):
            self.auth.admin_list_users(self.alice.user_id)

        # 管理员可查看并停用普通用户，旧令牌立即失效
        users = self.auth.admin_list_users(self.admin_info["user_id"])
        self.assertEqual(len(users), 2)
        sess = self.auth.login("alice_user", "Alice1234")
        self.auth.admin_set_active(self.admin_info["user_id"], self.alice.user_id, False)
        with self.assertRaises(AuthError):
            self.auth.authenticate_token(sess["token"])


if __name__ == "__main__":
    unittest.main()

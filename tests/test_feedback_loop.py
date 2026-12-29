"""Unit tests for 2C: Closed-loop Q&A feedback, Admin RBAC, Alembic 0004, and Badcase -> Verified Query promotion."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select

from app import config
from app.core.auth import AuthService
from app.core.meta_db import AuditLog, MetaDatabase
from app.core.tenant_context import TenantContext, TenantStore
from app.main import create_app
from app.services.feedback_service import FeedbackService
from app.services.verified_query_service import VerifiedQueryService
from app.sql_rag.agent_tool import create_sql_query_tool
from scripts.migrate_sqlite_to_postgres import migrate_meta_database


class TestFeedbackMigration(unittest.TestCase):
    def test_alembic_0004_upgrade_and_downgrade_chain(self) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            db_url = f"sqlite:///{(Path(tmp) / 'alembic_0004.db').as_posix()}"
            alembic_cfg = AlembicConfig(str(repo_root / "alembic.ini"))
            alembic_cfg.set_main_option("script_location", str(repo_root / "alembic"))
            alembic_cfg.set_main_option("sqlalchemy.url", db_url)

            command.upgrade(alembic_cfg, "head")
            engine = create_engine(db_url)
            try:
                self.assertTrue(inspect(engine).has_table("message_feedback"))
                cols = {c["name"] for c in inspect(engine).get_columns("message_feedback")}
                self.assertTrue(
                    {
                        "id",
                        "workspace_id",
                        "user_id",
                        "conversation_id",
                        "message_id",
                        "rating",
                        "reason",
                        "expected_note",
                        "status",
                        "corrected_sql",
                        "verified_query_id",
                    }
                    <= cols
                )
            finally:
                engine.dispose()

            command.downgrade(alembic_cfg, "0003_add_verified_queries")
            engine = create_engine(db_url)
            try:
                self.assertFalse(inspect(engine).has_table("message_feedback"))
                self.assertTrue(inspect(engine).has_table("verified_queries"))
            finally:
                engine.dispose()

            command.upgrade(alembic_cfg, "head")
            engine = create_engine(db_url)
            try:
                self.assertTrue(inspect(engine).has_table("message_feedback"))
            finally:
                engine.dispose()

    def test_migrate_sqlite_includes_message_feedback_idempotently(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_url = f"sqlite:///{(root / 'src.db').as_posix()}"
            dst_url = f"sqlite:///{(root / 'dst.db').as_posix()}"
            src_db = MetaDatabase(db_url=src_url)
            auth = AuthService(src_db, secret_key="fb-mig-secret")
            store = TenantStore(src_db, tenant_root=root / "ws")
            vq_svc = VerifiedQueryService(store)
            fb_svc = FeedbackService(store, vq_svc)

            u = auth.register("fb_mig_user", "Pass123456")
            ctx = TenantContext(user_id=u["user_id"], workspace_id=u["workspace_id"], username="fb_mig_user")
            ds = store.ensure_builtin_dataset(ctx)
            conv = store.create_conversation(ctx, title="迁移测试", dataset_id=ds["id"])
            store.append_message(ctx, conv["id"], role="user", content="订单数多少")
            a_msg = store.append_message(
                ctx,
                conv["id"],
                role="assistant",
                content="一共 3000 笔",
                sql_used="SELECT COUNT(*) FROM orders;",
            )
            fb_svc.submit_feedback(ctx, message_id=a_msg["id"], rating="down", reason="口径错误")
            src_db.close()

            res1 = migrate_meta_database(src_url, dst_url)
            res2 = migrate_meta_database(src_url, dst_url)
            self.assertTrue(res1["ok"])
            self.assertTrue(res2["ok"])
            self.assertEqual(res1["tables"]["message_feedback"]["target_rows"], 1)
            self.assertEqual(res2["tables"]["message_feedback"]["target_rows"], 1)


class TestFeedbackLoopAPIAndPromotion(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.app = create_app(
            meta_db_url=f"sqlite:///{(root / 'meta.db').as_posix()}",
            tenant_root=root / "workspaces",
            secret_key="test-feedback-secret-0123456789",
        )
        self.client_cm = TestClient(self.app)
        self.client = self.client_cm.__enter__()

        services = self.app.state.services
        admin_info = services.auth_service.register("admin_fb", "AdminPass123!", role="admin")
        admin_login = services.auth_service.login("admin_fb", "AdminPass123!")
        self.admin_headers = {"Authorization": f"Bearer {admin_login['token']}"}
        self.admin_user_id = admin_info["user_id"]

    def tearDown(self) -> None:
        self.client_cm.__exit__(None, None, None)
        self._tmp.cleanup()

    def _register_member(self, username: str) -> dict:
        r = self.client.post("/api/v1/auth/register", json={"username": username, "password": "Password123!"})
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    def _ask_mocked(self, headers: dict, question: str, dataset_id: str) -> dict:
        fake_res = {
            "answer": "当前总订单数为 3000 笔。",
            "sql_used": "SELECT COUNT(*) FROM orders;",
            "tool_trace": [
                {
                    "tool": "query_ecommerce_database",
                    "source": "text_to_sql",
                    "status": "ok",
                    "sql": "SELECT COUNT(*) FROM orders;",
                }
            ],
            "short_circuited": False,
            "route_layer": "text_to_sql",
            "route_detail": {
                "router_source": "manual",
                "metric_id": None,
                "metric_name": None,
                "tools_used": ["query_ecommerce_database"],
            },
            "router_source": "manual",
        }
        with patch("app.services.chat_service.run_agent_question", return_value=fake_res):
            r = self.client.post(
                "/api/v1/chat/ask",
                headers=headers,
                json={"question": question, "dataset_id": dataset_id},
            )
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_auth_idor_validation_and_upsert(self) -> None:
        # Unauthenticated -> 401
        self.assertEqual(
            self.client.post("/api/v1/chat/messages/msg1/feedback", json={"rating": "up"}).status_code,
            401,
        )
        self.assertEqual(self.client.get("/api/v1/admin/feedback").status_code, 401)

        alice = self._register_member("alice_fb")
        bob = self._register_member("bob_fb")
        h_alice = {"Authorization": f"Bearer {alice['token']}"}
        h_bob = {"Authorization": f"Bearer {bob['token']}"}

        ask = self._ask_mocked(h_alice, "有效订单有多少笔？", alice["default_dataset_id"])
        cid = ask["conversation_id"]
        assistant_msg_id = ask["message_id"]
        self.assertTrue(assistant_msg_id)

        msgs = self.client.get(f"/api/v1/conversations/{cid}/messages", headers=h_alice).json()["messages"]
        user_msg_id = msgs[0]["id"]

        # Rating user message or invalid rating -> 400
        self.assertEqual(
            self.client.post(
                f"/api/v1/chat/messages/{user_msg_id}/feedback", headers=h_alice, json={"rating": "down"}
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/chat/messages/{assistant_msg_id}/feedback", headers=h_alice, json={"rating": "meh"}
            ).status_code,
            400,
        )

        # Cross-tenant feedback submission & read -> 403
        self.assertEqual(
            self.client.post(
                f"/api/v1/chat/messages/{assistant_msg_id}/feedback", headers=h_bob, json={"rating": "down"}
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(f"/api/v1/conversations/{cid}/feedback", headers=h_bob).status_code,
            403,
        )

        # Submit down feedback -> pending, snapshots question/sql/route_layer
        r_down = self.client.post(
            f"/api/v1/chat/messages/{assistant_msg_id}/feedback",
            headers=h_alice,
            json={"rating": "down", "reason": "漏掉了状态过滤", "expected_note": "应只算 completed+paid"},
        )
        self.assertEqual(r_down.status_code, 200, r_down.text)
        fb = r_down.json()["feedback"]
        self.assertEqual(fb["rating"], "down")
        self.assertEqual(fb["status"], "pending")
        self.assertEqual(fb["question_text"], "有效订单有多少笔？")
        self.assertEqual(fb["original_sql"], "SELECT COUNT(*) FROM orders;")
        self.assertEqual(fb["route_layer"], "text_to_sql")

        # Upsert toggle to up -> resolved, same feedback ID
        r_up = self.client.post(
            f"/api/v1/chat/messages/{assistant_msg_id}/feedback",
            headers=h_alice,
            json={"rating": "up"},
        )
        self.assertEqual(r_up.status_code, 200)
        fb_up = r_up.json()["feedback"]
        self.assertEqual(fb_up["id"], fb["id"])
        self.assertEqual(fb_up["rating"], "up")
        self.assertEqual(fb_up["status"], "resolved")

        # Revoked token -> 401
        self.assertEqual(self.client.post("/api/v1/account/revoke-sessions", headers=h_alice).status_code, 200)
        self.assertEqual(
            self.client.get(f"/api/v1/conversations/{cid}/feedback", headers=h_alice).status_code,
            401,
        )

    def test_admin_rbac_and_closed_loop_promote_to_verified_query(self) -> None:
        member = self._register_member("member_loop")
        h_member = {"Authorization": f"Bearer {member['token']}"}
        other_member = self._register_member("other_member_loop")

        ask = self._ask_mocked(h_member, "有效订单一共是多少笔？", member["default_dataset_id"])
        msg_id = ask["message_id"]

        r_fb = self.client.post(
            f"/api/v1/chat/messages/{msg_id}/feedback",
            headers=h_member,
            json={"rating": "down", "reason": "SQL 漏过滤 cancelled", "expected_note": "只统计 completed 和 paid"},
        )
        self.assertEqual(r_fb.status_code, 200)
        fb_id = r_fb.json()["feedback"]["id"]

        # Ordinary member MUST receive 403 on all admin feedback endpoints
        self.assertEqual(self.client.get("/api/v1/admin/feedback", headers=h_member).status_code, 403)
        self.assertEqual(
            self.client.post(
                f"/api/v1/admin/feedback/{fb_id}/resolve",
                headers=h_member,
                json={"promote_to_verified": True, "corrected_sql": "SELECT 1;"},
            ).status_code,
            403,
        )

        # Admin lists pending badcases
        r_list = self.client.get("/api/v1/admin/feedback?status=pending&rating=down", headers=self.admin_headers)
        self.assertEqual(r_list.status_code, 200, r_list.text)
        items = r_list.json()["feedback"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["id"], fb_id)
        self.assertEqual(items[0]["username"], "member_loop")

        # Unsafe write SQL MUST be rejected with 400
        r_bad = self.client.post(
            f"/api/v1/admin/feedback/{fb_id}/resolve",
            headers=self.admin_headers,
            json={
                "corrected_sql": "DELETE FROM orders;",
                "promote_to_verified": True,
            },
        )
        self.assertEqual(r_bad.status_code, 400)

        # Admin fixes SQL and promotes directly into Verified Queries for the reporting workspace
        fixed_sql = "SELECT COUNT(*) AS valid_cnt FROM orders WHERE status IN ('completed', 'paid');"
        r_res = self.client.post(
            f"/api/v1/admin/feedback/{fb_id}/resolve",
            headers=self.admin_headers,
            json={
                "corrected_sql": fixed_sql,
                "promote_to_verified": True,
                "title": "有效订单修正模板",
                "aliases": ["有效订单总数修正版"],
            },
        )
        self.assertEqual(r_res.status_code, 200, r_res.text)
        resolved_fb = r_res.json()["feedback"]
        promoted_vq = r_res.json()["verified_query"]
        self.assertEqual(resolved_fb["status"], "resolved")
        self.assertEqual(resolved_fb["verified_query_id"], promoted_vq["id"])
        self.assertEqual(promoted_vq["workspace_id"], member["workspace_id"])

        # Audit log recorded
        with self.app.state.services.meta_db.session() as db:
            audits = db.scalars(
                select(AuditLog).where(
                    AuditLog.user_id == self.admin_user_id,
                    AuditLog.action == "admin.feedback.resolve",
                )
            ).all()
            self.assertEqual(len(audits), 1)

        # Closed loop verified: member's next identical question hits L0 verified_query directly!
        services = self.app.state.services
        member_ctx = TenantContext(
            user_id=member["user_id"],
            workspace_id=member["workspace_id"],
            username="member_loop",
        )
        other_ctx = TenantContext(
            user_id=other_member["user_id"],
            workspace_id=other_member["workspace_id"],
            username="other_member_loop",
        )
        member_resolver = services.verified_query_service.build_resolver(
            member_ctx,
            schema_pack="builtin",
            dataset_id=member["default_dataset_id"],
            db_path=config.ECOMMERCE_DB_PATH,
        )
        other_resolver = services.verified_query_service.build_resolver(
            other_ctx,
            schema_pack="builtin",
            dataset_id=other_member["default_dataset_id"],
            db_path=config.ECOMMERCE_DB_PATH,
        )
        sql_tool = create_sql_query_tool(
            config.ECOMMERCE_DB_PATH,
            "schema",
            lambda _p: (_ for _ in ()).throw(AssertionError("L0 should short-circuit without calling LLM")),
            metrics=[],
            schema_pack="builtin",
            verified_query_resolver=member_resolver,
        )
        hit = json.loads(sql_tool.invoke({"question": "有效订单一共是多少笔？"}))
        self.assertEqual(hit["status"], "ok")
        self.assertEqual(hit["source"], "verified_query")
        self.assertEqual(hit["verified_query_id"], promoted_vq["id"])
        self.assertEqual(hit["rows"], [[2623]])

        # Tenant isolation preserved: other workspace does NOT inherit promoted template
        self.assertIsNone(other_resolver("有效订单一共是多少笔？"))


if __name__ == "__main__":
    unittest.main()

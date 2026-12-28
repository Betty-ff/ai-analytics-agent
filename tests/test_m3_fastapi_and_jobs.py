"""Phase 3 M3.1 & M3.2 FastAPI 路由、安全对抗（401/403/413/下载隔离）与异步任务队列测试。"""
from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import config
from app.core.meta_db import Job
from app.main import create_app


class TestM3FastAPIAndJobs(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.db_url = f"sqlite:///{(root / 'meta.db').as_posix()}"
        self.tenant_root = root / "workspaces"
        self.app = create_app(
            meta_db_url=self.db_url,
            tenant_root=self.tenant_root,
            secret_key="test-phase3-secret-key-0123456789",
        )
        self.client_cm = TestClient(self.app)
        self.client = self.client_cm.__enter__()

    def tearDown(self):
        self.client_cm.__exit__(None, None, None)
        self._tmp.cleanup()

    def _register(self, username: str, password: str = "Pass123456") -> dict:
        resp = self.client.post("/api/v1/auth/register", json={"username": username, "password": password})
        self.assertEqual(resp.status_code, 201, resp.text)
        return resp.json()

    def test_openapi_and_health_probes(self):
        r_health = self.client.get("/health")
        self.assertEqual(r_health.status_code, 200)
        self.assertEqual(r_health.json()["status"], "ok")

        r_ready = self.client.get("/ready")
        self.assertEqual(r_ready.status_code, 200)
        self.assertTrue(r_ready.json()["ready"])

        r_openapi = self.client.get("/openapi.json")
        self.assertEqual(r_openapi.status_code, 200)
        paths = r_openapi.json()["paths"]
        self.assertIn("/api/v1/auth/login", paths)
        self.assertIn("/api/v1/datasets/upload", paths)
        self.assertIn("/api/v1/overview/dashboard", paths)
        self.assertIn("/api/v1/chat/ask", paths)
        self.assertIn("/api/v1/reports/{report_id}/download", paths)
        self.assertIn("/api/v1/jobs/{job_id}", paths)

    def test_auth_401_missing_tampered_and_token_version_revocation(self):
        # 1. Missing token -> 401
        self.assertEqual(self.client.get("/api/v1/datasets").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/overview/dashboard").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/jobs").status_code, 401)

        # 2. Tampered token -> 401
        self.assertEqual(
            self.client.get("/api/v1/datasets", headers={"Authorization": "Bearer fake.signature"}).status_code,
            401,
        )

        # 3. Valid token works, then change_password increments token_version -> old token 401
        u = self._register("alice_sec")
        old_headers = {"Authorization": f"Bearer {u['token']}"}
        self.assertEqual(self.client.get("/api/v1/auth/me", headers=old_headers).status_code, 200)

        r_pw = self.client.post(
            "/api/v1/account/change-password",
            headers=old_headers,
            json={"old_password": "Pass123456", "new_password": "NewPass123456"},
        )
        self.assertEqual(r_pw.status_code, 200)
        new_token = r_pw.json()["token"]

        # Old token immediately rejected (token_version mismatch)
        self.assertEqual(self.client.get("/api/v1/datasets", headers=old_headers).status_code, 401)
        # New token accepted
        new_headers = {"Authorization": f"Bearer {new_token}"}
        self.assertEqual(self.client.get("/api/v1/datasets", headers=new_headers).status_code, 200)

        # Revoke all sessions -> new token also 401
        self.assertEqual(self.client.post("/api/v1/account/revoke-sessions", headers=new_headers).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/datasets", headers=new_headers).status_code, 401)

    def test_cross_tenant_idor_blocked_with_403(self):
        alice = self._register("alice_idor")
        bob = self._register("bob_idor")
        h_alice = {"Authorization": f"Bearer {alice['token']}"}
        h_bob = {"Authorization": f"Bearer {bob['token']}"}

        # Alice creates a conversation
        c_resp = self.client.post("/api/v1/conversations", headers=h_alice, json={"title": "Alice Secret"})
        self.assertEqual(c_resp.status_code, 201)
        conv_id = c_resp.json()["conversation"]["id"]

        # Bob cannot read, rename, or delete Alice's conversation (403)
        self.assertEqual(self.client.get(f"/api/v1/conversations/{conv_id}/messages", headers=h_bob).status_code, 403)
        self.assertEqual(
            self.client.patch(f"/api/v1/conversations/{conv_id}", headers=h_bob, json={"title": "Hacked"}).status_code,
            403,
        )
        self.assertEqual(self.client.delete(f"/api/v1/conversations/{conv_id}", headers=h_bob).status_code, 403)

        # Bob cannot query Alice's dataset
        alice_ds = alice["default_dataset_id"]
        self.assertEqual(
            self.client.get(f"/api/v1/overview/dashboard?dataset_id={alice_ds}", headers=h_bob).status_code,
            403,
        )

        # Even if client injects raw workspace_id / user_id in query/body, token determines identity
        r_me = self.client.get(f"/api/v1/auth/me?workspace_id={alice['workspace_id']}", headers=h_bob)
        self.assertEqual(r_me.status_code, 200)
        self.assertEqual(r_me.json()["workspace_id"], bob["workspace_id"])

        # Non-admin user blocked on /api/v1/admin/users
        self.assertEqual(self.client.get("/api/v1/admin/users", headers=h_bob).status_code, 403)

    def test_upload_413_limit_and_report_download_isolation(self):
        alice = self._register("alice_rep")
        bob = self._register("bob_rep")
        h_alice = {"Authorization": f"Bearer {alice['token']}"}
        h_bob = {"Authorization": f"Bearer {bob['token']}"}

        # 413 Payload Too Large when MAX_UPLOAD_MB=1 and payload > 1MB
        with patch.dict(os.environ, {"MAX_UPLOAD_MB": "1"}):
            big_bytes = b"order_date,total_amount\n" + (b"2025-01-01,100\n" * 100000)
            r_413 = self.client.post(
                "/api/v1/datasets/preview",
                headers=h_alice,
                files={"file": ("big.csv", big_bytes, "text/csv")},
            )
            self.assertEqual(r_413.status_code, 413)

        # Authenticated report download & preview headers + cross-tenant 403
        # Create a small mock report record directly in Alice's workspace
        services = self.app.state.services
        from app.api.deps import to_tenant_context
        ctx_alice = to_tenant_context(services.auth_service.authenticate_token(alice["token"]))
        rep_dir = ctx_alice.report_dir("rep_test_01", root=services.tenant_store.tenant_root)
        rep_dir.mkdir(parents=True, exist_ok=True)
        html_file = rep_dir / "analysis_report.html"
        md_file = rep_dir / "analysis_report.md"
        html_file.write_text("<html><body><h1>Alice Report</h1></body></html>", encoding="utf-8")
        md_file.write_text("# Alice Report", encoding="utf-8")
        saved = services.tenant_store.save_report_record(
            ctx_alice,
            dataset_id=alice["default_dataset_id"],
            sections=["overview"],
            use_llm=False,
            cache_key="ck_test_01",
            md_path=str(md_file),
            html_path=str(html_file),
        )
        rid = saved["id"]

        r_dl = self.client.get(f"/api/v1/reports/{rid}/download?format=md", headers=h_alice)
        self.assertEqual(r_dl.status_code, 200)
        self.assertEqual(r_dl.headers.get("x-content-type-options"), "nosniff")
        self.assertIn("attachment", r_dl.headers.get("content-disposition", ""))

        r_prev = self.client.get(f"/api/v1/reports/{rid}/preview", headers=h_alice)
        self.assertEqual(r_prev.status_code, 200)
        self.assertIn("sandbox", r_prev.headers.get("content-security-policy", ""))

        # Bob gets 403 on Alice's report download and preview
        self.assertEqual(self.client.get(f"/api/v1/reports/{rid}/download?format=md", headers=h_bob).status_code, 403)
        self.assertEqual(self.client.get(f"/api/v1/reports/{rid}/preview", headers=h_bob).status_code, 403)

    def test_async_job_202_polling_cancel_and_crash_recovery(self):
        alice = self._register("alice_job")
        bob = self._register("bob_job")
        h_alice = {"Authorization": f"Bearer {alice['token']}"}
        h_bob = {"Authorization": f"Bearer {bob['token']}"}

        # Submit async report job (mocked fast) -> must return 202 in <200ms
        with patch.object(
            self.app.state.services.report_service,
            "generate_report",
            return_value={"report_id": "r123", "cached": False},
        ):
            t0 = time.perf_counter()
            r_sub = self.client.post(
                "/api/v1/reports/generate",
                headers=h_alice,
                json={"use_llm": False, "async_mode": True},
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000
            self.assertEqual(r_sub.status_code, 202)
            self.assertLess(elapsed_ms, 500)
            job_id = r_sub.json()["job"]["id"]

            # Bob cannot view or cancel Alice's job -> 403
            self.assertEqual(self.client.get(f"/api/v1/jobs/{job_id}", headers=h_bob).status_code, 403)
            self.assertEqual(self.client.post(f"/api/v1/jobs/{job_id}/cancel", headers=h_bob).status_code, 403)

            # Poll until succeeded
            final_status = ""
            for _ in range(30):
                rj = self.client.get(f"/api/v1/jobs/{job_id}", headers=h_alice)
                self.assertEqual(rj.status_code, 200)
                final_status = rj.json()["job"]["status"]
                if final_status in ("succeeded", "failed"):
                    break
                time.sleep(0.05)
            self.assertEqual(final_status, "succeeded")

        # Simulate process crash leaving an orphan 'running' job -> reconcile marks it failed
        services = self.app.state.services
        with services.meta_db.session() as db:
            orphan = Job(
                workspace_id=alice["workspace_id"],
                user_id=alice["user_id"],
                job_type="dataset_etl",
                status="running",
                progress=0.4,
            )
            db.add(orphan)
            db.flush()
            orphan_id = orphan.id

        recovered = services.job_service.reconcile_orphaned_jobs()
        self.assertGreaterEqual(recovered, 1)
        r_orph = self.client.get(f"/api/v1/jobs/{orphan_id}", headers=h_alice)
        self.assertEqual(r_orph.status_code, 200)
        self.assertEqual(r_orph.json()["job"]["status"], "failed")
        self.assertIn("重启", r_orph.json()["job"]["error_msg"])

    def test_production_mode_fails_fast_without_auth_secret(self):
        with patch.dict(os.environ, {"APP_ENV": "production", "AUTH_SECRET_KEY": ""}, clear=False):
            with self.assertRaises(RuntimeError) as ctx:
                create_app(meta_db_url=self.db_url, tenant_root=self.tenant_root)
            self.assertIn("AUTH_SECRET_KEY", str(ctx.exception))

    def test_spa_history_fallback_and_reserved_prefixes(self):
        dist_dir = Path(config.BASE_DIR) / "frontend" / "dist"
        index_file = dist_dir / "index.html"
        if not index_file.exists():
            self.skipTest("frontend/dist/index.html not built")

        for spa_path in ("/overview", "/chat/conv-123", "/datasets/import", "/settings/security", "/admin/users"):
            resp = self.client.get(spa_path)
            self.assertEqual(resp.status_code, 200, f"{spa_path} should return SPA index")
            self.assertIn("text/html", resp.headers.get("content-type", ""))
            self.assertIn('<div id="root"></div>', resp.text)

        for reserved in (
            "/api/v1/does-not-exist",
            "/assets/nonexistent.js",
            "/storage/meta/app_meta.db",
            "/storage/workspaces/secret/data.csv",
            "/docs/nonexistent",
            "/health/extra",
            "/ready/extra",
        ):
            resp = self.client.get(reserved)
            self.assertEqual(resp.status_code, 404, f"{reserved} must return 404, not SPA index")

        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertEqual(self.client.get("/ready").status_code, 200)
        self.assertEqual(self.client.get("/docs").status_code, 200)
        self.assertEqual(self.client.get("/openapi.json").status_code, 200)


if __name__ == "__main__":
    unittest.main()

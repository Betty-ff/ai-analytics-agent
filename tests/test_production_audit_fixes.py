"""Regression tests for the 6-scenario production-readiness audit fixes."""
from __future__ import annotations

import tempfile
import unittest
import warnings
from pathlib import Path

from fastapi.testclient import TestClient

from app.analytics.report.pdf_renderer import PDFReportGenerator, _sanitize_pdf_text
from app.main import create_app


def _make_csv_bytes(rows: list[dict], encoding: str = "utf-8") -> bytes:
    headers = list(rows[0].keys())
    lines = [",".join(headers)] + [
        ",".join(str(r.get(h, "")) for h in headers) for r in rows
    ]
    return ("\n".join(lines) + "\n").encode(encoding)


class TestProductionAuditFixes(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.app = create_app(
            meta_db_url=f"sqlite:///{(root / 'meta.db').as_posix()}",
            tenant_root=root / "workspaces",
            secret_key="audit-fix-secret-key-0123456789abcdef",
        )
        self.client_cm = TestClient(self.app)
        self.client = self.client_cm.__enter__()
        resp = self.client.post(
            "/api/v1/auth/register",
            json={"username": "audit_user", "password": "Password123!"},
        )
        self.assertEqual(resp.status_code, 201, resp.text)
        self.headers = {"Authorization": f"Bearer {resp.json()['token']}"}

    def tearDown(self):
        self.client_cm.__exit__(None, None, None)
        self._tmp.cleanup()

    def test_binary_file_disguised_as_csv_rejected_400(self):
        payload = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\xff\xfe"
        r_prev = self.client.post(
            "/api/v1/datasets/preview",
            headers=self.headers,
            files={"file": ("fake.csv", payload, "text/csv")},
        )
        self.assertEqual(r_prev.status_code, 400, r_prev.text)
        self.assertIn("二进制", r_prev.json().get("detail", ""))

        r_up = self.client.post(
            "/api/v1/datasets/upload?async_mode=false",
            headers=self.headers,
            files={"file": ("fake.csv", payload, "text/csv")},
            data={"column_overrides": "{}"},
        )
        self.assertEqual(r_up.status_code, 400, r_up.text)

    def test_header_only_zero_row_csv_upload_rejected_400(self):
        header_only = b"order_id,order_date,total_amount\n"
        r_up = self.client.post(
            "/api/v1/datasets/upload?async_mode=false",
            headers=self.headers,
            files={"file": ("header_only.csv", header_only, "text/csv")},
            data={"column_overrides": "{}"},
        )
        self.assertEqual(r_up.status_code, 400, r_up.text)
        self.assertIn("0 行", r_up.json().get("detail", ""))

    def test_missing_required_role_csv_upload_rejected_400(self):
        no_amount = _make_csv_bytes(
            [{"order_id": f"O{i}", "order_date": "2025-01-01", "note": "x"} for i in range(10)]
        )
        r_up = self.client.post(
            "/api/v1/datasets/upload?async_mode=false",
            headers=self.headers,
            files={"file": ("no_amount.csv", no_amount, "text/csv")},
            data={"column_overrides": "{}"},
        )
        self.assertEqual(r_up.status_code, 400, r_up.text)
        self.assertIn("total_amount", r_up.json().get("detail", ""))

    def test_minimal_gbk_csv_without_region_category_returned_works_end_to_end(self):
        gbk_rows = [
            {
                "订单号": f"ORD{i:03d}",
                "下单日期": f"2025-0{(i % 6) + 1}-{(i % 20) + 1:02d}",
                "销售额": 100 + i * 10,
            }
            for i in range(1, 45)
        ]
        gbk_bytes = _make_csv_bytes(gbk_rows, encoding="gbk")
        r_up = self.client.post(
            "/api/v1/datasets/upload?async_mode=false",
            headers=self.headers,
            files={"file": ("gbk_minimal.csv", gbk_bytes, "text/csv")},
            data={"column_overrides": "{}", "time_budget": "5"},
        )
        self.assertEqual(r_up.status_code, 200, r_up.text)
        ds = r_up.json()["dataset"]
        self.assertEqual(ds["row_count"], 44)
        ds_id = ds["id"]

        r_dash = self.client.get(
            f"/api/v1/overview/dashboard?dataset_id={ds_id}", headers=self.headers
        )
        self.assertEqual(r_dash.status_code, 200, r_dash.text)

        r_flt = self.client.get(
            f"/api/v1/overview/filters?dataset_id={ds_id}", headers=self.headers
        )
        self.assertEqual(r_flt.status_code, 200, r_flt.text)
        self.assertEqual(r_flt.json()["regions"], [])
        self.assertEqual(r_flt.json()["categories"], [])

        r_sc = self.client.post(
            "/api/v1/overview/scenes",
            headers=self.headers,
            json={"dataset_id": ds_id, "time_grain": "month", "region": "北京", "category": "家电"},
        )
        self.assertEqual(r_sc.status_code, 200, r_sc.text)
        body = r_sc.json()
        self.assertEqual(body["by_city"], [])
        self.assertEqual(body["by_category"], [])
        self.assertGreater(body["summary"]["total_orders"], 0)

    def test_pdf_renderer_sanitizes_emojis_and_avoids_uni_deprecation(self):
        raw = "⚠️ 注意 ✅ 完成 ❌ 异常 🔴 高 💡 建议 📊 概览"
        cleaned = _sanitize_pdf_text(raw)
        for ch in ("⚠", "\ufe0f", "✅", "❌", "🔴", "💡", "📊"):
            self.assertNotIn(ch, cleaned)
        self.assertIn("[注意]", cleaned)
        self.assertIn("[完成]", cleaned)
        self.assertIn("[异常]", cleaned)
        self.assertIn("[高]", cleaned)
        self.assertIn("[建议]", cleaned)

        from fpdf import FPDF

        gen = PDFReportGenerator()
        pdf = FPDF()
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", DeprecationWarning)
            ok = gen._setup_fonts(pdf)
        if gen.font_path:
            self.assertTrue(ok)
        uni_deprecations = [
            w for w in caught if issubclass(w.category, DeprecationWarning) and "uni" in str(w.message)
        ]
        self.assertEqual(uni_deprecations, [])


if __name__ == "__main__":
    unittest.main()

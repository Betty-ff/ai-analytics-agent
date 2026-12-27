"""Phase 1 存储路径收敛与 LLM 适配器就绪测试（P1-E）。"""
from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from app import config
from app.core import meta_db, tenant_context
from app.core.governed_data import enrich_governed_order_frame, governed_category_return_rates
from app.sql_rag.ollama_model import check_llm_health, create_chat_model


class TestPhase1StorageAndLLM(unittest.TestCase):
    def test_storage_paths_converged_under_storage_root(self) -> None:
        storage_root = Path(config.STORAGE_ROOT).resolve()
        self.assertEqual(Path(config.META_DB_PATH).resolve(), (storage_root / "meta" / "app_meta.db").resolve())
        self.assertEqual(Path(config.TENANT_WORKSPACES_ROOT).resolve(), (storage_root / "workspaces").resolve())
        self.assertEqual(Path(config.WIDE_DB_PATH).resolve(), (storage_root / "dynamic" / "current_wide.db").resolve())
        self.assertEqual(Path(config.STORAGE_LOGS_DIR).resolve(), (storage_root / "logs").resolve())
        self.assertIn("storage", Path(meta_db.DEFAULT_META_DB_PATH).parts)
        self.assertIn("storage", Path(tenant_context.DEFAULT_TENANT_ROOT).parts)

    def test_meta_db_enables_wal_and_busy_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "wal_test.db"
            mdb = meta_db.MetaDatabase(f"sqlite:///{db_file}")
            conn = sqlite3.connect(str(db_file))
            try:
                mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
                self.assertEqual(str(mode).lower(), "wal")
            finally:
                conn.close()
                mdb.close()

    def test_llm_config_supports_openai_ollama_and_vllm(self) -> None:
        with patch.dict(
            os.environ,
            {
                "LLM_PROVIDER": "vllm",
                "VLLM_BASE_URL": "http://127.0.0.1:8000/v1",
                "VLLM_MODEL": "Qwen/Qwen2.5-7B-Instruct",
                "LLM_TIMEOUT_SECONDS": "45",
                "LLM_MAX_RETRIES": "3",
            },
            clear=False,
        ):
            cfg = config.get_llm_config()
            self.assertEqual(cfg.provider, "vllm")
            self.assertEqual(cfg.base_url, "http://127.0.0.1:8000/v1")
            self.assertEqual(cfg.model, "Qwen/Qwen2.5-7B-Instruct")
            self.assertEqual(cfg.api_key, "EMPTY")
            self.assertEqual(cfg.timeout_seconds, 45.0)
            self.assertEqual(cfg.max_retries, 3)

            with patch("langchain_openai.ChatOpenAI") as mock_chat:
                create_chat_model(provider="vllm")
                _, kwargs = mock_chat.call_args
                self.assertNotIn("extra_body", kwargs)
                self.assertEqual(kwargs["timeout"], 45.0)
                self.assertEqual(kwargs["max_retries"], 3)

    def test_llm_config_deepseek_injects_disable_thinking(self) -> None:
        with patch.dict(
            os.environ,
            {
                "LLM_PROVIDER": "openai",
                "OPENAI_API_KEY": "sk-test",
                "OPENAI_BASE_URL": "https://api.deepseek.com",
                "OPENAI_DISABLE_THINKING": "1",
            },
            clear=False,
        ):
            with patch("langchain_openai.ChatOpenAI") as mock_chat:
                create_chat_model(provider="openai")
                _, kwargs = mock_chat.call_args
                self.assertEqual(kwargs.get("extra_body"), {"thinking": {"type": "disabled"}})

    def test_check_llm_health_graceful_on_missing_key_or_unreachable(self) -> None:
        cfg_no_key = config.get_llm_config(provider="openai", api_key="")
        res1 = check_llm_health(cfg_no_key)
        self.assertFalse(res1["ok"])
        self.assertIn("OPENAI_API_KEY", res1["detail"])

        cfg_bad = config.get_llm_config(provider="ollama", base_url="http://127.0.0.1:1", timeout_seconds=1.0)
        res2 = check_llm_health(cfg_bad)
        self.assertFalse(res2["ok"])

    def test_governed_helpers_skip_custom_wide_db(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            custom_db = Path(tmp) / "custom_wide.db"
            custom_db.write_bytes(b"")
            df = pd.DataFrame({"order_id": ["1", "2"], "total_amount": [10.0, 20.0]})
            out = enrich_governed_order_frame(df, db_path=custom_db)
            self.assertNotIn("is_valid", out.columns)
            rates = governed_category_return_rates(db_path=custom_db)
            self.assertEqual(rates, [])


if __name__ == "__main__":
    unittest.main()

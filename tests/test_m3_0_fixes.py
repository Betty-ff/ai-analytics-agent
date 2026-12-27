"""M3.0 准入收口回归测试：工具懒加载、作用域隔离、花括号安全与多租户回调鉴权。"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch


class TestM30Fixes(unittest.TestCase):
    def test_scoped_tools_lock_initialized_at_module_scope(self):
        import app.core.tools as tools

        self.assertIsNotNone(tools._SCOPED_TOOLS_LOCK)
        self.assertIsInstance(tools._SCOPED_TOOLS_LOCK, type(threading.Lock()))

    def test_knowledge_base_is_lazy_proxy(self):
        import app.core.tools as tools

        self.assertIsInstance(tools._knowledge_base, tools._LazyKnowledgeBaseProxy)

    def test_finalize_answer_respects_explicit_is_dynamic(self):
        import app.core.agent as agent

        captured = {}

        def _fake_ground(messages, model, rag_tool_results=None, trusted_context=""):
            captured["trusted_context"] = trusted_context
            return "测试总结回答内容足够清晰。"

        with (
            patch.object(agent, "create_ollama_model_callable", return_value=lambda p: "ok"),
            patch.object(agent, "ground_agent_messages", side_effect=_fake_ground),
        ):
            agent.finalize_answer([], is_dynamic=True)
            self.assertEqual(captured["trusted_context"], "")
            agent.finalize_answer([], is_dynamic=False)
            self.assertEqual(captured["trusted_context"], agent.BASELINE_ANCHORS)

    def test_append_diagnosis_charts_uses_explicit_db_and_dynamic(self):
        import app.core.agent as agent

        class _FakeMsg:
            name = "diagnose_returns"

        # is_dynamic=True 即使全局不是 dynamic 也不应追加诊断图
        with patch.object(agent.config, "is_using_dynamic", return_value=False):
            out = agent._append_diagnosis_charts("原文", [_FakeMsg()], is_dynamic=True, db_path="/tmp/x.db")
            self.assertEqual(out, "原文")

        # is_dynamic=False 且显式传 db_path 时，透传给诊断函数而非读全局 config
        seen = {}

        def _fake_diag(db_path, advice_callable=None):
            seen["db_path"] = db_path
            return {"ok": True}

        with (
            patch.object(agent.config, "is_using_dynamic", return_value=True),
            patch.object(agent, "run_returns_diagnosis", side_effect=_fake_diag),
            patch.object(agent, "charts_as_markdown", return_value="![chart](data:image/png;base64,abc)"),
        ):
            out = agent._append_diagnosis_charts("原文", [_FakeMsg()], is_dynamic=False, db_path="/scoped/a.db")
            self.assertEqual(seen["db_path"], "/scoped/a.db")
            self.assertIn("![chart]", out)

    def test_dynamic_system_prompt_handles_curly_braces_in_schema(self):
        import app.core.agent as agent

        with (
            patch.object(agent, "create_chat_model", return_value=object()),
            patch.object(agent, "create_agent", return_value=object()) as mock_create,
            patch("app.core.tools.build_tools_for_dataset", return_value=[]),
            patch.object(agent, "build_schema_context", return_value="table sales {amount: float, note: {raw}}"),
        ):
            agent.create_my_agent(db_path="fake.db", artifacts_dir="fake_art", is_dynamic=True)
            kwargs = mock_create.call_args.kwargs
            self.assertIn("{raw}", kwargs["system_prompt"])

    def test_storage_hygiene_script_passes(self):
        from scripts.check_storage_hygiene import check_hygiene

        issues = check_hygiene()
        self.assertEqual(issues, [], f"Storage hygiene issues remain: {issues}")

    def test_app_tenant_callbacks_reject_invalid_token(self):
        from app.ui import gradio_legacy as gradio_app

        # 无效 token 不得回退全局 refresh_visualization 或放行操作
        raw = gradio_app._tenant_refresh_overview("invalid.token", "")
        parsed = json.loads(raw)
        self.assertIn("登录已失效", parsed.get("status", ""))

        rows, _, _, summary = gradio_app._tenant_on_file_upload(None, "invalid.token", "")
        self.assertEqual(rows, [])
        self.assertIn("登录已失效", summary)

        _, status = gradio_app._tenant_apply_mapping(None, [], "invalid.token", "")
        self.assertIn("登录已失效", status)

        _, _, _, _, reload_status = gradio_app._tenant_reload_mapping(None, "invalid.token", "")
        self.assertIn("登录已失效", reload_status)

        html, hist, _ = gradio_app._tenant_clear_chat_step("invalid.token", "")
        self.assertEqual(hist, [])
        self.assertIn("登录已失效", html)


if __name__ == "__main__":
    unittest.main()

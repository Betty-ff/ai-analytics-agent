"""Unit tests for 2B: SSE streaming chat endpoint, agent stream, auth/IDOR guards, and zero dirty writes."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.agent import stream_agent_question
from app.core.meta_db import AuditLog, Conversation, Message
from app.main import create_app


def _parse_sse_events(raw_text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    normalized = raw_text.replace("\r\n", "\n")
    for block in normalized.split("\n\n"):
        event_name = ""
        data_lines: list[str] = []
        for line in block.split("\n"):
            if not line or line.startswith(":"):
                continue
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if event_name and data_lines:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events


class _StreamingFakeAgent:
    """Simulates LangGraph CompiledStateGraph.stream(stream_mode=['updates', 'messages'])."""

    def __init__(self, items: list[tuple[str, object]]) -> None:
        self.items = items
        self.seen_modes = None

    def stream(self, _payload: dict, *, stream_mode=None):
        self.seen_modes = stream_mode
        for item in self.items:
            yield item


class _InvokeOnlyFakeAgent:
    def __init__(self, messages: list) -> None:
        self.messages = messages

    def invoke(self, _payload: dict) -> dict:
        return {"messages": self.messages}


class _FakeKnowledgeTool:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def invoke(self, _args: dict) -> str:
        return json.dumps(self.payload, ensure_ascii=False)


class TestAgentStreaming(unittest.TestCase):
    def test_langgraph_stream_emits_stage_delta_and_result(self) -> None:
        tool_call_msg = SimpleNamespace(
            type="ai",
            content="",
            tool_calls=[{"name": "query_ecommerce_database", "args": {"question": "总订单数"}, "id": "tc1"}],
        )
        tool_msg = SimpleNamespace(
            type="tool",
            name="query_ecommerce_database",
            content=json.dumps(
                {
                    "status": "ok",
                    "source": "verified_query",
                    "verified_query_id": "vq_1",
                    "verified_query_title": "标准订单数",
                    "confidence": 1.0,
                    "match_type": "exact",
                    "sql": "SELECT COUNT(*) FROM orders;",
                },
                ensure_ascii=False,
            ),
        )
        final_ai_msg = SimpleNamespace(type="ai", content="当前总订单数为 3000 笔。")
        chunk_1 = SimpleNamespace(type="AIMessageChunk", content="当前总订单数为 ")
        chunk_2 = SimpleNamespace(type="AIMessageChunk", content="3000 笔。")
        tool_chunk_ignored = SimpleNamespace(type="AIMessageChunk", content="should_ignore", tool_call_chunks=[{"name": "x"}])

        agent = _StreamingFakeAgent(
            [
                ("updates", {"model": {"messages": [tool_call_msg]}}),
                ("updates", {"tools": {"messages": [tool_msg]}}),
                ("messages", (tool_chunk_ignored, {"langgraph_node": "model"})),
                ("messages", (chunk_1, {"langgraph_node": "model"})),
                ("messages", (chunk_2, {"langgraph_node": "model"})),
                ("updates", {"model": {"messages": [final_ai_msg]}}),
            ]
        )

        with patch("app.core.agent.finalize_answer", return_value="当前总订单数为 3000 笔。"):
            events = list(
                stream_agent_question(
                    "总订单数",
                    agent=agent,
                    intent_router="manual",
                    is_dynamic=True,
                )
            )

        self.assertEqual(agent.seen_modes, ["updates", "messages"])
        names = [e["event"] for e in events]
        self.assertIn("stage", names)
        self.assertIn("delta", names)
        self.assertEqual(names[-1], "result")

        deltas = "".join(e["data"]["text"] for e in events if e["event"] == "delta")
        self.assertEqual(deltas, "当前总订单数为 3000 笔。")

        stages = [e["data"] for e in events if e["event"] == "stage"]
        self.assertTrue(any(s["step"] == "routing" for s in stages))
        self.assertTrue(any(s["step"] == "sql_query" and s.get("source") == "verified_query" for s in stages))
        self.assertTrue(any(s["step"] == "verifying" for s in stages))
        self.assertTrue(any(s["step"] == "generating" for s in stages))

        res = events[-1]["data"]
        self.assertEqual(res["route_layer"], "verified_query")
        self.assertEqual(res["route_detail"]["verified_query_id"], "vq_1")
        self.assertEqual(res["sql_used"], "SELECT COUNT(*) FROM orders;")

    def test_invoke_only_agent_and_rag_short_circuit_streaming(self) -> None:
        # 1. Invoke-only fallback
        invoke_agent = _InvokeOnlyFakeAgent(
            [
                {"type": "human", "content": "本月 GMV"},
                {
                    "type": "tool",
                    "name": "query_ecommerce_database",
                    "content": json.dumps(
                        {
                            "status": "ok",
                            "source": "metric_layer",
                            "metric_id": "gmv",
                            "metric_name": "GMV",
                            "sql": "SELECT SUM(total_amount) FROM sales;",
                        }
                    ),
                },
                {"type": "ai", "content": "GMV 为 100 万。"},
            ]
        )
        with patch("app.core.agent.finalize_answer", return_value="GMV 为 100 万。"):
            out = list(
                stream_agent_question(
                    "本月 GMV",
                    agent=invoke_agent,
                    intent_router="manual",
                    is_dynamic=True,
                )
            )
        self.assertEqual("".join(e["data"]["text"] for e in out if e["event"] == "delta"), "GMV 为 100 万。")
        self.assertEqual(out[-1]["data"]["route_layer"], "metric_layer")

        # 2. RAG insufficient evidence short-circuit
        rag_tool = _FakeKnowledgeTool({"status": "insufficient_knowledge", "reason": "no docs", "results": []})
        out_sc = list(
            stream_agent_question(
                "当前库存还剩多少？",
                agent=_InvokeOnlyFakeAgent([]),
                knowledge_tool=rag_tool,
                intent_router="manual",
                is_dynamic=False,
            )
        )
        self.assertTrue(out_sc[-1]["data"]["short_circuited"])
        self.assertEqual(out_sc[-1]["data"]["route_layer"], "rag_insufficient")
        self.assertTrue(any(e["event"] == "delta" for e in out_sc))

    def test_cancel_event_stops_stream_without_result(self) -> None:
        cancel = threading.Event()
        chunk_1 = SimpleNamespace(type="AIMessageChunk", content="第一段")
        chunk_2 = SimpleNamespace(type="AIMessageChunk", content="第二段")
        agent = _StreamingFakeAgent(
            [
                ("messages", (chunk_1, {"langgraph_node": "model"})),
                ("messages", (chunk_2, {"langgraph_node": "model"})),
            ]
        )
        collected = []
        for ev in stream_agent_question(
            "测试取消",
            agent=agent,
            intent_router="manual",
            is_dynamic=True,
            cancel_event=cancel,
        ):
            collected.append(ev)
            if ev["event"] == "delta":
                cancel.set()

        self.assertFalse(any(e["event"] == "result" for e in collected))


class TestChatSSEEndpoint(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.app = create_app(
            meta_db_url=f"sqlite:///{(root / 'meta.db').as_posix()}",
            tenant_root=root / "workspaces",
            secret_key="test-sse-secret-key-0123456789",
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

    def test_auth_401_idor_403_and_blank_question_400(self) -> None:
        # Unauthenticated -> 401
        self.assertEqual(
            self.client.post("/api/v1/chat/ask/stream", json={"question": "hi"}).status_code,
            401,
        )

        alice = self._register("alice_sse")
        bob = self._register("bob_sse")
        h_alice = {"Authorization": f"Bearer {alice['token']}"}
        h_bob = {"Authorization": f"Bearer {bob['token']}"}

        # Blank question -> 400
        self.assertEqual(
            self.client.post("/api/v1/chat/ask/stream", headers=h_alice, json={"question": "   "}).status_code,
            400,
        )

        # Cross-tenant dataset_id -> 403
        self.assertEqual(
            self.client.post(
                "/api/v1/chat/ask/stream",
                headers=h_bob,
                json={"question": "查数据", "dataset_id": alice["default_dataset_id"]},
            ).status_code,
            403,
        )

        # Cross-tenant conversation_id -> 403
        conv_resp = self.client.post("/api/v1/conversations", headers=h_alice, json={"title": "Alice private"})
        self.assertEqual(conv_resp.status_code, 201)
        alice_cid = conv_resp.json()["conversation"]["id"]
        self.assertEqual(
            self.client.post(
                "/api/v1/chat/ask/stream",
                headers=h_bob,
                json={"question": "偷看", "conversation_id": alice_cid},
            ).status_code,
            403,
        )

        # Revoked token -> 401
        self.assertEqual(self.client.post("/api/v1/account/revoke-sessions", headers=h_alice).status_code, 200)
        self.assertEqual(
            self.client.post("/api/v1/chat/ask/stream", headers=h_alice, json={"question": "hi"}).status_code,
            401,
        )

    def test_stream_persists_messages_and_audit_on_success(self) -> None:
        alice = self._register("alice_stream_ok")
        h_alice = {"Authorization": f"Bearer {alice['token']}"}

        def fake_stream(*_args, **_kwargs):
            yield {"event": "stage", "data": {"step": "routing", "label": "正在路由意图…"}}
            yield {"event": "stage", "data": {"step": "sql_query", "label": "已命中 L1 受控指标层", "source": "metric_layer"}}
            yield {"event": "delta", "data": {"text": "总 GMV 为 "}}
            yield {"event": "delta", "data": {"text": "994 万元。"}}
            yield {
                "event": "result",
                "data": {
                    "answer": "总 GMV 为 994 万元。",
                    "sql_used": "SELECT SUM(total_amount) FROM sales;",
                    "tool_trace": [
                        {
                            "tool": "query_ecommerce_database",
                            "source": "metric_layer",
                            "metric_id": "gmv",
                            "metric_name": "GMV",
                            "status": "ok",
                        }
                    ],
                    "short_circuited": False,
                    "route_layer": "metric_layer",
                    "route_detail": {
                        "router_source": "legacy_manual",
                        "metric_id": "gmv",
                        "metric_name": "GMV",
                        "tools_used": ["query_ecommerce_database"],
                    },
                    "router_source": "legacy_manual",
                },
            }

        with patch("app.services.chat_service.stream_agent_question", side_effect=fake_stream):
            with self.client.stream(
                "POST",
                "/api/v1/chat/ask/stream",
                headers=h_alice,
                json={"question": "总 GMV 是多少？", "dataset_id": alice["default_dataset_id"]},
            ) as resp:
                self.assertEqual(resp.status_code, 200)
                self.assertIn("text/event-stream", resp.headers.get("content-type", ""))
                self.assertEqual(resp.headers.get("x-accel-buffering"), "no")
                raw = "".join(resp.iter_text())

        events = _parse_sse_events(raw)
        event_names = [name for name, _ in events]
        self.assertEqual(event_names, ["stage", "stage", "delta", "delta", "done"])
        done_payload = events[-1][1]
        self.assertEqual(done_payload["answer"], "总 GMV 为 994 万元。")
        self.assertEqual(done_payload["route_layer"], "metric_layer")
        self.assertEqual(done_payload["route_detail"]["metric_id"], "gmv")
        cid = done_payload["conversation_id"]

        # Verify persisted messages and audit log
        msgs = self.client.get(f"/api/v1/conversations/{cid}/messages", headers=h_alice).json()["messages"]
        self.assertEqual(len(msgs), 2)
        self.assertEqual(msgs[0]["content"], "总 GMV 是多少？")
        self.assertEqual(msgs[1]["content"], "总 GMV 为 994 万元。")
        self.assertEqual(msgs[1]["sql_used"], "SELECT SUM(total_amount) FROM sales;")

        with self.app.state.services.meta_db.session() as db:
            audits = db.scalars(
                select(AuditLog).where(
                    AuditLog.workspace_id == alice["workspace_id"],
                    AuditLog.action == "chat.ask.stream",
                )
            ).all()
            self.assertEqual(len(audits), 1)

    def test_stream_error_writes_zero_dirty_records(self) -> None:
        alice = self._register("alice_stream_err")
        h_alice = {"Authorization": f"Bearer {alice['token']}"}

        def failing_stream(*_args, **_kwargs):
            yield {"event": "stage", "data": {"step": "routing", "label": "正在路由意图…"}}
            yield {"event": "delta", "data": {"text": "半截输出"}}
            raise RuntimeError("LLM connection dropped")

        with patch("app.services.chat_service.stream_agent_question", side_effect=failing_stream):
            with self.client.stream(
                "POST",
                "/api/v1/chat/ask/stream",
                headers=h_alice,
                json={"question": "会失败的问题", "dataset_id": alice["default_dataset_id"]},
            ) as resp:
                self.assertEqual(resp.status_code, 200)
                raw = "".join(resp.iter_text())

        events = _parse_sse_events(raw)
        self.assertEqual(events[-1][0], "error")
        self.assertIn("LLM connection dropped", events[-1][1]["message"])

        # ZERO dirty writes in MetaDB
        with self.app.state.services.meta_db.session() as db:
            convs = db.scalars(
                select(Conversation).where(Conversation.workspace_id == alice["workspace_id"])
            ).all()
            msgs = db.scalars(select(Message)).all()
            audits = db.scalars(
                select(AuditLog).where(
                    AuditLog.workspace_id == alice["workspace_id"],
                    AuditLog.action == "chat.ask.stream",
                )
            ).all()
            self.assertEqual(len(convs), 0)
            self.assertEqual(len(msgs), 0)
            self.assertEqual(len(audits), 0)

    def test_cancel_event_in_service_writes_zero_dirty_records(self) -> None:
        alice = self._register("alice_stream_cancel")
        services = self.app.state.services
        from app.core.tenant_context import TenantContext

        ctx = TenantContext(
            user_id=alice["user_id"],
            workspace_id=alice["workspace_id"],
            username="alice_stream_cancel",
        )
        stream_ctx = services.chat_service.prepare_stream_context(
            ctx,
            question="会被取消的问题",
            dataset_id=alice["default_dataset_id"],
        )
        cancel = threading.Event()

        def partial_stream(*_args, **_kwargs):
            yield {"event": "stage", "data": {"step": "routing", "label": "路由中"}}
            yield {"event": "delta", "data": {"text": "部分"}}
            yield {"event": "result", "data": {"answer": "完整"}}

        with patch("app.services.chat_service.stream_agent_question", side_effect=partial_stream):
            emitted = []
            for ev, data in services.chat_service.ask_stream(ctx, stream_ctx, cancel_event=cancel):
                emitted.append((ev, data))
                if ev == "delta":
                    cancel.set()

        self.assertFalse(any(ev == "done" for ev, _ in emitted))
        with services.meta_db.session() as db:
            convs = db.scalars(
                select(Conversation).where(Conversation.workspace_id == alice["workspace_id"])
            ).all()
            msgs = db.scalars(select(Message)).all()
            self.assertEqual(len(convs), 0)
            self.assertEqual(len(msgs), 0)

    def test_non_streaming_chat_ask_remains_compatible(self) -> None:
        alice = self._register("alice_legacy_ask")
        h_alice = {"Authorization": f"Bearer {alice['token']}"}
        fake_res = {
            "answer": "兼容性测试回答",
            "sql_used": "SELECT 1;",
            "tool_trace": [],
            "short_circuited": False,
            "route_layer": "direct_llm",
            "route_detail": {"router_source": "manual", "metric_id": None, "metric_name": None, "tools_used": []},
            "router_source": "manual",
        }
        with patch("app.services.chat_service.run_agent_question", return_value=fake_res):
            r = self.client.post(
                "/api/v1/chat/ask",
                headers=h_alice,
                json={"question": "兼容测试", "dataset_id": alice["default_dataset_id"]},
            )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["answer"], "兼容性测试回答")


if __name__ == "__main__":
    unittest.main()

"""Unit tests for the chat route layer extraction and exposure."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.core.agent import (
    _extract_tool_trace,
    _resolve_route_summary,
    run_agent_question,
)
from app.core.meta_db import MetaDatabase, User, Workspace
from app.core.tenant_context import TenantContext, TenantStore
from app.services.chat_service import ChatService


class FakeKnowledgeTool:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def invoke(self, _args: dict) -> str:
        return json.dumps(self.payload, ensure_ascii=False)


class FakeAgent:
    def __init__(self, messages: list) -> None:
        self.messages = messages

    def invoke(self, _payload: dict) -> dict:
        return {"messages": self.messages}


class TestExtractToolTrace(unittest.TestCase):
    def test_extracts_json_fields_and_ignores_non_tool_messages(self) -> None:
        messages = [
            {"type": "human", "content": "本月GMV是多少？"},
            SimpleNamespace(
                type="tool",
                name="query_ecommerce_database",
                content=json.dumps(
                    {
                        "status": "ok",
                        "source": "metric_layer",
                        "metric_id": "gmv_total",
                        "metric_name": "GMV",
                        "sql": "SELECT SUM(total_amount) AS gmv FROM orders;",
                    },
                    ensure_ascii=False,
                ),
            ),
            {
                "type": "tool",
                "name": "query_ecommerce_database",
                "content": json.dumps(
                    {
                        "status": "ok",
                        "source": "text_to_sql",
                        "metric_id": None,
                        "metric_name": None,
                        "sql": "SELECT COUNT(*) FROM orders;",
                    },
                    ensure_ascii=False,
                ),
            },
            {"type": "ai", "content": "GMV 为 100。"},
        ]

        sql_used, trace = _extract_tool_trace(messages)

        self.assertEqual(sql_used, "SELECT COUNT(*) FROM orders;")
        self.assertEqual(len(trace), 2)
        self.assertEqual(trace[0]["tool"], "query_ecommerce_database")
        self.assertEqual(trace[0]["source"], "metric_layer")
        self.assertEqual(trace[0]["metric_id"], "gmv_total")
        self.assertEqual(trace[0]["metric_name"], "GMV")
        self.assertEqual(trace[0]["status"], "ok")
        self.assertEqual(trace[0]["sql"], "SELECT SUM(total_amount) AS gmv FROM orders;")

        self.assertEqual(trace[1]["source"], "text_to_sql")
        self.assertIsNone(trace[1]["metric_id"])
        self.assertIsNone(trace[1]["metric_name"])
        self.assertEqual(trace[1]["status"], "ok")

    def test_extracts_error_json_without_sql_and_plain_sql_fallback(self) -> None:
        messages = [
            {
                "type": "tool",
                "name": "query_ecommerce_database",
                "content": json.dumps(
                    {
                        "status": "error",
                        "error_type": "sql_guard_error",
                        "message": "forbidden",
                    }
                ),
            },
            {
                "type": "tool",
                "name": "custom_sql_tool",
                "content": "Query executed:\nSELECT order_id FROM orders LIMIT 5;",
            },
        ]

        sql_used, trace = _extract_tool_trace(messages)

        self.assertEqual(sql_used, "SELECT order_id FROM orders LIMIT 5")
        self.assertEqual(trace[0]["status"], "error")
        self.assertNotIn("sql", trace[0])
        self.assertNotIn("source", trace[0])
        self.assertEqual(trace[1]["sql"], "SELECT order_id FROM orders LIMIT 5")


class TestResolveRouteSummary(unittest.TestCase):
    def test_all_eight_route_layers(self) -> None:
        # 1. rag_insufficient
        layer, detail = _resolve_route_summary(
            [{"tool": "query_ecommerce_database", "source": "metric_layer", "status": "ok"}],
            short_circuited=True,
            prefetched_rag_result={"status": "insufficient_evidence"},
            router_source="legacy_manual",
        )
        self.assertEqual(layer, "rag_insufficient")
        self.assertEqual(detail["router_source"], "legacy_manual")

        # 2. metric_layer
        layer, detail = _resolve_route_summary(
            [
                {
                    "tool": "query_ecommerce_database",
                    "source": "metric_layer",
                    "metric_id": "gmv",
                    "metric_name": "成交总额",
                    "status": "ok",
                }
            ],
            short_circuited=False,
            prefetched_rag_result=None,
            router_source="llm",
        )
        self.assertEqual(layer, "metric_layer")
        self.assertEqual(detail["metric_id"], "gmv")
        self.assertEqual(detail["metric_name"], "成交总额")
        self.assertEqual(detail["tools_used"], ["query_ecommerce_database"])

        # 3. semantic_layer
        layer, _ = _resolve_route_summary(
            [
                {
                    "tool": "query_ecommerce_database",
                    "source": "semantic_layer",
                    "status": "ok",
                }
            ],
            short_circuited=False,
            prefetched_rag_result=None,
            router_source="llm",
        )
        self.assertEqual(layer, "semantic_layer")

        # 4. text_to_sql (via source)
        layer, _ = _resolve_route_summary(
            [
                {
                    "tool": "query_ecommerce_database",
                    "source": "text_to_sql",
                    "metric_id": None,
                    "metric_name": None,
                    "sql": "SELECT 1",
                }
            ],
            short_circuited=False,
            prefetched_rag_result=None,
            router_source="llm",
        )
        self.assertEqual(layer, "text_to_sql")

        # 5. diagnosis
        for tool_name in ("diagnose_gmv", "diagnose_returns"):
            layer, detail = _resolve_route_summary(
                [{"tool": tool_name}],
                short_circuited=False,
                prefetched_rag_result=None,
                router_source="llm",
            )
            self.assertEqual(layer, "diagnosis")
            self.assertEqual(detail["tools_used"], [tool_name])

        # 6. rag (via tool or prefetched_rag_result)
        layer_tool, _ = _resolve_route_summary(
            [{"tool": "search_metric_knowledge"}],
            short_circuited=False,
            prefetched_rag_result=None,
            router_source="legacy_manual",
        )
        layer_prefetch, _ = _resolve_route_summary(
            [],
            short_circuited=False,
            prefetched_rag_result={"status": "ok", "hits": [{"source": "doc"}]},
            router_source="legacy_manual",
        )
        self.assertEqual(layer_tool, "rag")
        self.assertEqual(layer_prefetch, "rag")

        # 7. ml_tool
        for tool_name in (
            "predict_sales",
            "customer_segmentation",
            "return_prediction",
            "feature_importance",
        ):
            layer, _ = _resolve_route_summary(
                [{"tool": tool_name}],
                short_circuited=False,
                prefetched_rag_result=None,
                router_source="llm",
            )
            self.assertEqual(layer, "ml_tool")

        # 8. direct_llm
        layer_empty, _ = _resolve_route_summary(
            [],
            short_circuited=False,
            prefetched_rag_result=None,
            router_source="legacy_manual",
        )
        layer_error_no_sql, _ = _resolve_route_summary(
            [{"tool": "query_ecommerce_database", "status": "error"}],
            short_circuited=False,
            prefetched_rag_result=None,
            router_source="legacy_manual",
        )
        self.assertEqual(layer_empty, "direct_llm")
        self.assertEqual(layer_error_no_sql, "direct_llm")

    def test_precedence_and_non_error_db_source_selection(self) -> None:
        # Prefetched RAG + query_ecommerce_database -> DB source wins over rag
        layer, detail = _resolve_route_summary(
            [
                {
                    "tool": "query_ecommerce_database",
                    "source": "metric_layer",
                    "metric_id": "orders_cnt",
                    "metric_name": "订单数",
                    "status": "ok",
                }
            ],
            short_circuited=False,
            prefetched_rag_result={"status": "ok"},
            router_source="legacy_manual",
        )
        self.assertEqual(layer, "metric_layer")
        self.assertEqual(detail["metric_id"], "orders_cnt")

        # Earlier ok metric_layer followed by errored text_to_sql -> last non-error valid source wins
        layer, detail = _resolve_route_summary(
            [
                {
                    "tool": "query_ecommerce_database",
                    "source": "metric_layer",
                    "metric_id": "gmv",
                    "metric_name": "GMV",
                    "status": "ok",
                },
                {
                    "tool": "query_ecommerce_database",
                    "source": "text_to_sql",
                    "metric_id": None,
                    "metric_name": None,
                    "status": "error",
                },
            ],
            short_circuited=False,
            prefetched_rag_result=None,
            router_source="llm",
        )
        self.assertEqual(layer, "metric_layer")
        self.assertEqual(detail["metric_id"], "gmv")
        self.assertEqual(detail["tools_used"], ["query_ecommerce_database"])

        # All valid-source entries errored -> still takes last valid source
        layer, _ = _resolve_route_summary(
            [
                {
                    "tool": "query_ecommerce_database",
                    "source": "semantic_layer",
                    "status": "error",
                }
            ],
            short_circuited=False,
            prefetched_rag_result=None,
            router_source="llm",
        )
        self.assertEqual(layer, "semantic_layer")

        # diagnosis > rag > ml_tool
        layer, detail = _resolve_route_summary(
            [
                {"tool": "search_metric_knowledge"},
                {"tool": "diagnose_gmv"},
                {"tool": "predict_sales"},
            ],
            short_circuited=False,
            prefetched_rag_result={"status": "ok"},
            router_source="llm",
        )
        self.assertEqual(layer, "diagnosis")
        self.assertEqual(
            detail["tools_used"],
            ["search_metric_knowledge", "diagnose_gmv", "predict_sales"],
        )

        layer, _ = _resolve_route_summary(
            [{"tool": "predict_sales"}, {"tool": "search_metric_knowledge"}],
            short_circuited=False,
            prefetched_rag_result=None,
            router_source="llm",
        )
        self.assertEqual(layer, "rag")

        # Fallback to text_to_sql ONLY when sql is non-empty
        layer, _ = _resolve_route_summary(
            [{"tool": "query_ecommerce_database", "sql": "SELECT 1"}],
            short_circuited=False,
            prefetched_rag_result=None,
            router_source="llm",
        )
        self.assertEqual(layer, "text_to_sql")


class TestRunAgentQuestionRouteLayer(unittest.TestCase):
    def test_short_circuited_branch_returns_route_layer_and_detail(self) -> None:
        fake_knowledge = FakeKnowledgeTool(
            {
                "status": "insufficient_knowledge",
                "reason": "no_relevant_docs",
                "results": [],
            }
        )

        class NeverCalledAgent:
            def invoke(self, _payload: dict) -> dict:
                raise AssertionError("Agent should not be invoked when short-circuited")

        result = run_agent_question(
            "当前库存还剩多少？",
            agent=NeverCalledAgent(),
            knowledge_tool=fake_knowledge,
            intent_router="manual",
            is_dynamic=False,
        )

        self.assertTrue(result["short_circuited"])
        self.assertEqual(result["route_layer"], "rag_insufficient")
        self.assertEqual(len(result["tool_trace"]), 1)
        self.assertEqual(result["tool_trace"][0]["tool"], "search_metric_knowledge")
        self.assertEqual(result["tool_trace"][0]["source"], "prefetched_rag")
        self.assertEqual(
            result["route_detail"],
            {
                "router_source": "legacy_manual",
                "metric_id": None,
                "metric_name": None,
                "tools_used": ["search_metric_knowledge"],
            },
        )
        for key in (
            "messages",
            "answer",
            "prefetched_rag_result",
            "intent_router",
            "router_source",
            "knowledge_plan",
            "short_circuited",
            "sql_used",
            "tool_trace",
            "route_layer",
            "route_detail",
        ):
            self.assertIn(key, result)

    def test_normal_branch_returns_route_layer_and_detail(self) -> None:
        fake_messages = [
            {"type": "human", "content": "本月GMV多少"},
            {
                "type": "tool",
                "name": "query_ecommerce_database",
                "content": json.dumps(
                    {
                        "status": "ok",
                        "source": "metric_layer",
                        "metric_id": "gmv_total",
                        "metric_name": "GMV",
                        "sql": "SELECT SUM(total_amount) FROM orders;",
                    },
                    ensure_ascii=False,
                ),
            },
            {"type": "ai", "content": "本月 GMV 为 994 万。"},
        ]
        with patch("app.core.agent.finalize_answer", return_value="本月 GMV 为 994 万。"):
            result = run_agent_question(
                "本月GMV多少",
                agent=FakeAgent(fake_messages),
                intent_router="manual",
                is_dynamic=True,
            )

        self.assertFalse(result["short_circuited"])
        self.assertEqual(result["route_layer"], "metric_layer")
        self.assertEqual(result["router_source"], "dynamic_dataset")
        self.assertEqual(
            result["route_detail"],
            {
                "router_source": "dynamic_dataset",
                "metric_id": "gmv_total",
                "metric_name": "GMV",
                "tools_used": ["query_ecommerce_database"],
            },
        )
        self.assertEqual(result["sql_used"], "SELECT SUM(total_amount) FROM orders;")
        self.assertEqual(len(result["tool_trace"]), 1)
        self.assertEqual(result["tool_trace"][0]["source"], "metric_layer")


class TestChatServiceRouteLayer(unittest.TestCase):
    def test_ask_exposes_route_fields_and_persists_tool_trace(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            meta_db = MetaDatabase(db_url=f"sqlite:///{tmp_path / 'meta.db'}")
            try:
                with meta_db.session() as db:
                    user = User(
                        id="user_1",
                        username="alice",
                        password_hash="hash",
                        role="member",
                    )
                    ws = Workspace(
                        id="ws_1",
                        name="Alice Workspace",
                        owner_id="user_1",
                    )
                    db.add(user)
                    db.add(ws)

                store = TenantStore(meta_db, tenant_root=tmp_path / "workspaces")
                ctx = TenantContext(
                    user_id="user_1",
                    workspace_id="ws_1",
                    username="alice",
                    role="member",
                )
                ds = store.register_dataset(
                    ctx,
                    name="Test Dataset",
                    db_path=str(tmp_path / "biz.db"),
                    artifacts_dir=str(tmp_path / "artifacts"),
                    schema_pack="builtin",
                    row_count=100,
                    version_hash="abc123",
                )
                service = ChatService(store)

                fake_agent_result = {
                    "answer": "总订单数为 3000。",
                    "sql_used": "SELECT COUNT(*) FROM orders;",
                    "tool_trace": [
                        {
                            "tool": "query_ecommerce_database",
                            "preview": '{"status": "ok"}',
                            "sql": "SELECT COUNT(*) FROM orders;",
                            "source": "metric_layer",
                            "metric_id": "order_count",
                            "metric_name": "订单数",
                            "status": "ok",
                        }
                    ],
                    "short_circuited": False,
                    "router_source": "legacy_manual",
                    "route_layer": "metric_layer",
                    "route_detail": {
                        "router_source": "legacy_manual",
                        "metric_id": "order_count",
                        "metric_name": "订单数",
                        "tools_used": ["query_ecommerce_database"],
                    },
                }

                with patch(
                    "app.services.chat_service.run_agent_question",
                    return_value=fake_agent_result,
                ):
                    resp = service.ask(
                        ctx,
                        question="总订单数是多少？",
                        dataset_id=ds["id"],
                    )

                self.assertEqual(resp["route_layer"], "metric_layer")
                self.assertEqual(resp["router_source"], "legacy_manual")
                self.assertEqual(
                    resp["route_detail"],
                    fake_agent_result["route_detail"],
                )
                self.assertEqual(resp["sql_used"], "SELECT COUNT(*) FROM orders;")
                self.assertFalse(resp["short_circuited"])

                messages = service.get_messages(ctx, resp["conversation_id"])
                self.assertEqual(len(messages), 2)
                assistant_msg = messages[1]
                self.assertEqual(assistant_msg["role"], "assistant")
                self.assertEqual(assistant_msg["tool_trace"][0]["source"], "metric_layer")
                self.assertEqual(assistant_msg["tool_trace"][0]["metric_id"], "order_count")
                self.assertEqual(assistant_msg["tool_trace"][0]["metric_name"], "订单数")
                self.assertEqual(assistant_msg["tool_trace"][0]["status"], "ok")
            finally:
                meta_db.close()

    def test_prefetched_rag_is_recorded_in_tool_trace_and_wide_overview_hits_l1(self) -> None:
        from app import config
        from app.sql_rag.metrics import select_metric

        # 1. Prefetched RAG should populate tool_trace so reloaded history still resolves to rag
        rag_tool = FakeKnowledgeTool(
            {
                "status": "ok",
                "query": "GMV 和净销售额的统计口径有什么区别？",
                "results": [
                    {
                        "source": "metric_dictionary",
                        "section": "1. 收入指标 / GMV",
                        "content": "GMV 包含明细折扣后金额。",
                    }
                ],
            }
        )
        fake_agent = FakeAgent(
            [
                {"type": "human", "content": "GMV 和净销售额的统计口径有什么区别？"},
                {"type": "ai", "content": "GMV 与净销售额的区别如下（来源：metric_dictionary）。"},
            ]
        )
        out = run_agent_question(
            "GMV 和净销售额的统计口径有什么区别？",
            agent=fake_agent,
            knowledge_tool=rag_tool,
            intent_router="manual",
            is_dynamic=False,
        )
        self.assertEqual(out["route_layer"], "rag")
        self.assertTrue(len(out["tool_trace"]) >= 1)
        self.assertEqual(out["tool_trace"][0]["tool"], "search_metric_knowledge")
        self.assertEqual(out["tool_trace"][0]["source"], "prefetched_rag")
        self.assertIn("metric_dictionary", out["tool_trace"][0]["preview"])

        # 2. Wide metrics registry should match composite overview query directly on L1
        wide_metrics = json.loads(Path(config.WIDE_METRICS_PATH).read_text(encoding="utf-8"))
        matched = select_metric("统计当前数据集的总销售额、订单数与客单价", wide_metrics)
        self.assertIsNotNone(matched)
        self.assertEqual(matched["id"], "wide_overview_summary")


if __name__ == "__main__":
    unittest.main()

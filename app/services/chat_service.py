"""多租户智能问数与会话持久化服务。"""
from __future__ import annotations

from collections.abc import Iterator
import threading
from typing import Any

from app import config
from app.core.agent import run_agent_question, stream_agent_question
from app.core.tenant_context import TenantContext, TenantStore
from app.services.verified_query_service import VerifiedQueryService


class ChatService:
    """封装租户隔离的会话 CRUD 与 Agent 问答编排。"""

    def __init__(
        self,
        store: TenantStore,
        *,
        verified_query_service: VerifiedQueryService | None = None,
    ) -> None:
        self.store = store
        self.verified_query_service = verified_query_service or VerifiedQueryService(store)

    def list_conversations(self, ctx: TenantContext) -> list[dict[str, Any]]:
        return self.store.list_conversations(ctx)

    def create_conversation(
        self,
        ctx: TenantContext,
        *,
        title: str = "新对话",
        dataset_id: str | None = None,
        reuse_empty: bool = True,
    ) -> dict[str, Any]:
        ds_id = dataset_id or self.store.ensure_builtin_dataset(ctx)["id"]
        # 校验 dataset_id 归属当前 workspace
        self.store.get_dataset(ctx, ds_id)
        return self.store.create_conversation(
            ctx,
            title=title,
            dataset_id=ds_id,
            reuse_empty=reuse_empty,
        )

    def rename_conversation(self, ctx: TenantContext, conversation_id: str, new_title: str) -> None:
        self.store.rename_conversation(ctx, conversation_id, new_title)

    def delete_conversation(self, ctx: TenantContext, conversation_id: str) -> None:
        self.store.delete_conversation(ctx, conversation_id)

    def get_messages(self, ctx: TenantContext, conversation_id: str) -> list[dict[str, Any]]:
        return self.store.get_messages(ctx, conversation_id)

    def ask(
        self,
        ctx: TenantContext,
        *,
        question: str,
        dataset_id: str | None = None,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        q = (question or "").strip()
        if not q:
            raise ValueError("问题不能为空")

        ds = self.store.get_dataset(ctx, dataset_id) if dataset_id else self.store.ensure_builtin_dataset(ctx)
        cid = conversation_id
        if not cid:
            conv = self.store.create_conversation(
                ctx,
                title=q[:24],
                dataset_id=ds["id"],
                reuse_empty=True,
            )
            cid = conv["id"]

        prior_msgs = self.store.get_messages(ctx, cid)
        history = [{"role": m["role"], "content": m["content"]} for m in prior_msgs]

        pack = ds.get("schema_pack", "builtin")
        is_dynamic = pack == "custom"
        metrics_path = (
            config.WIDE_METRICS_PATH
            if is_dynamic
            else config.resolve_knowledge_file("metrics.json", pack)
        )

        vq_resolver = self.verified_query_service.build_resolver(
            ctx,
            schema_pack=pack,
            dataset_id=ds["id"],
            db_path=ds["db_path"],
        )

        self.store.append_message(ctx, cid, role="user", content=q)
        result = run_agent_question(
            q,
            history=history,
            db_path=ds["db_path"],
            artifacts_dir=ds["artifacts_dir"],
            is_dynamic=is_dynamic,
            metrics_path=metrics_path,
            schema_pack=pack,
            version_key=ds.get("version_hash", ""),
            workspace_id=ctx.workspace_id,
            dataset_id=ds["id"],
            verified_query_resolver=vq_resolver,
        )
        answer = result.get("answer") or "(Agent 未返回内容)"
        assistant_msg = self.store.append_message(
            ctx,
            cid,
            role="assistant",
            content=answer,
            sql_used=result.get("sql_used"),
            tool_trace=result.get("tool_trace"),
        )
        self.store.record_audit(
            ctx,
            "chat.ask",
            {"conversation_id": cid, "dataset_id": ds["id"], "schema_pack": pack},
        )
        return {
            "conversation_id": cid,
            "dataset_id": ds["id"],
            "message_id": assistant_msg["id"],
            "answer": answer,
            "sql_used": result.get("sql_used"),
            "tool_trace": result.get("tool_trace", []),
            "short_circuited": bool(result.get("short_circuited", False)),
            "route_layer": result.get("route_layer"),
            "route_detail": result.get("route_detail"),
            "router_source": result.get("router_source"),
        }

    def prepare_stream_context(
        self,
        ctx: TenantContext,
        *,
        question: str,
        dataset_id: str | None = None,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        """在启动 SSE 流前同步校验问题与租户归属（零数据库写入）。"""
        q = (question or "").strip()
        if not q:
            raise ValueError("问题不能为空")

        ds = self.store.get_dataset(ctx, dataset_id) if dataset_id else self.store.ensure_builtin_dataset(ctx)
        history: list[dict[str, str]] = []
        if conversation_id:
            # 校验 conversation_id 归属当前 workspace + user，越权抛出 PermissionError
            prior_msgs = self.store.get_messages(ctx, conversation_id)
            history = [{"role": m["role"], "content": m["content"]} for m in prior_msgs]

        return {
            "question": q,
            "dataset": ds,
            "conversation_id": conversation_id,
            "history": history,
        }

    def ask_stream(
        self,
        ctx: TenantContext,
        stream_ctx: dict[str, Any],
        *,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[tuple[str, dict[str, Any]]]:
        """执行流式问数并产出 ``(event_name, payload)`` 元组。

        仅在正常完成且未取消时原子持久化会话、用户/助手消息与审计日志；
        异常或中断时零脏写。
        """

        def _cancelled() -> bool:
            return cancel_event is not None and cancel_event.is_set()

        q: str = stream_ctx["question"]
        ds: dict[str, Any] = stream_ctx["dataset"]
        cid: str | None = stream_ctx.get("conversation_id")
        history: list[dict[str, str]] = stream_ctx.get("history") or []

        pack = ds.get("schema_pack", "builtin")
        is_dynamic = pack == "custom"
        metrics_path = (
            config.WIDE_METRICS_PATH
            if is_dynamic
            else config.resolve_knowledge_file("metrics.json", pack)
        )
        vq_resolver = self.verified_query_service.build_resolver(
            ctx,
            schema_pack=pack,
            dataset_id=ds["id"],
            db_path=ds["db_path"],
        )

        final_result: dict[str, Any] | None = None
        try:
            for item in stream_agent_question(
                q,
                history=history,
                db_path=ds["db_path"],
                artifacts_dir=ds["artifacts_dir"],
                is_dynamic=is_dynamic,
                metrics_path=metrics_path,
                schema_pack=pack,
                version_key=ds.get("version_hash", ""),
                workspace_id=ctx.workspace_id,
                dataset_id=ds["id"],
                verified_query_resolver=vq_resolver,
                cancel_event=cancel_event,
            ):
                if _cancelled():
                    return
                ev = item.get("event")
                data = item.get("data") or {}
                if ev == "result":
                    final_result = data
                elif ev in ("stage", "delta"):
                    yield ev, data
        except Exception as exc:
            if _cancelled():
                return
            yield (
                "error",
                {
                    "code": "stream_error",
                    "message": f"问数执行失败: {exc}",
                    "recoverable": True,
                },
            )
            return

        if _cancelled() or final_result is None:
            return

        answer = final_result.get("answer") or "(Agent 未返回内容)"
        try:
            target_cid = cid
            if not target_cid:
                conv = self.store.create_conversation(
                    ctx,
                    title=q[:24],
                    dataset_id=ds["id"],
                    reuse_empty=True,
                )
                target_cid = conv["id"]

            self.store.append_message(ctx, target_cid, role="user", content=q)
            assistant_msg = self.store.append_message(
                ctx,
                target_cid,
                role="assistant",
                content=answer,
                sql_used=final_result.get("sql_used"),
                tool_trace=final_result.get("tool_trace"),
            )
            self.store.record_audit(
                ctx,
                "chat.ask.stream",
                {"conversation_id": target_cid, "dataset_id": ds["id"], "schema_pack": pack},
            )
        except Exception as exc:
            yield (
                "error",
                {
                    "code": "stream_error",
                    "message": f"会话结果保存失败: {exc}",
                    "recoverable": True,
                },
            )
            return

        yield (
            "done",
            {
                "conversation_id": target_cid,
                "dataset_id": ds["id"],
                "message_id": assistant_msg["id"],
                "answer": answer,
                "sql_used": final_result.get("sql_used"),
                "tool_trace": final_result.get("tool_trace", []),
                "short_circuited": bool(final_result.get("short_circuited", False)),
                "route_layer": final_result.get("route_layer"),
                "route_detail": final_result.get("route_detail"),
                "router_source": final_result.get("router_source"),
            },
        )

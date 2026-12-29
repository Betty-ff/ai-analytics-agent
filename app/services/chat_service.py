"""多租户智能问数与会话持久化服务。"""
from __future__ import annotations

from typing import Any

from app import config
from app.core.agent import run_agent_question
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
        self.store.append_message(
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
            "answer": answer,
            "sql_used": result.get("sql_used"),
            "tool_trace": result.get("tool_trace", []),
            "short_circuited": bool(result.get("short_circuited", False)),
            "route_layer": result.get("route_layer"),
            "route_detail": result.get("route_detail"),
            "router_source": result.get("router_source"),
        }

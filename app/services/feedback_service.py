"""问答反馈与 Badcase 一键沉淀 Verified Queries 服务（2C）。"""
from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import case, desc, select

from app.core.agent import _resolve_route_summary
from app.core.meta_db import Conversation, Dataset, Message, MessageFeedback, User, Workspace
from app.core.tenant_context import TenantContext, TenantStore
from app.services.verified_query_service import VerifiedQueryService
from app.sql_rag.sql_guard import validate_readonly_sql

_VALID_RATINGS = frozenset({"up", "down"})
_VALID_STATUSES = frozenset({"pending", "resolved"})


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _serialize_feedback(
    row: MessageFeedback,
    *,
    username: str | None = None,
    workspace_name: str | None = None,
    dataset_name: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": row.id,
        "workspace_id": row.workspace_id,
        "user_id": row.user_id,
        "conversation_id": row.conversation_id,
        "message_id": row.message_id,
        "dataset_id": row.dataset_id,
        "schema_pack": row.schema_pack,
        "question_text": row.question_text,
        "answer_excerpt": row.answer_excerpt,
        "original_sql": row.original_sql,
        "route_layer": row.route_layer,
        "rating": row.rating,
        "reason": row.reason,
        "expected_note": row.expected_note,
        "status": row.status,
        "corrected_sql": row.corrected_sql,
        "verified_query_id": row.verified_query_id,
        "resolved_by": row.resolved_by,
        "resolved_at": row.resolved_at.isoformat() if row.resolved_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }
    if username is not None:
        payload["username"] = username
    if workspace_name is not None:
        payload["workspace_name"] = workspace_name
    if dataset_name is not None:
        payload["dataset_name"] = dataset_name
    return payload


def _derive_route_layer_from_message(msg: Message) -> str:
    trace: list[dict[str, Any]] = []
    if msg.tool_trace_json:
        try:
            parsed = json.loads(msg.tool_trace_json)
            if isinstance(parsed, list):
                trace = [item for item in parsed if isinstance(item, dict)]
        except json.JSONDecodeError:
            trace = []
    try:
        layer, _detail = _resolve_route_summary(
            trace,
            short_circuited=False,
            prefetched_rag_result=None,
            router_source=None,
        )
        return layer
    except Exception:
        return "direct_llm"


class FeedbackService:
    """成员消息反馈与管理员 Badcase 处理/沉淀服务。"""

    def __init__(
        self,
        store: TenantStore,
        verified_query_service: VerifiedQueryService,
    ) -> None:
        self.store = store
        self.meta_db = store.meta_db
        self.verified_query_service = verified_query_service

    def submit_feedback(
        self,
        ctx: TenantContext,
        *,
        message_id: str,
        rating: str,
        reason: str | None = None,
        expected_note: str | None = None,
    ) -> dict[str, Any]:
        clean_rating = (rating or "").strip().lower()
        if clean_rating not in _VALID_RATINGS:
            raise ValueError(f"非法反馈类型: {rating}（仅支持 up / down）")

        clean_reason = (reason or "").strip()[:2000] or None
        clean_expected = (expected_note or "").strip()[:2000] or None

        with self.meta_db.session() as db:
            msg = db.get(Message, message_id)
            if msg is None:
                raise PermissionError(f"消息不存在或无权访问: {message_id}")
            conv = db.get(Conversation, msg.conversation_id)
            if conv is None or conv.workspace_id != ctx.workspace_id or conv.user_id != ctx.user_id:
                raise PermissionError(f"消息不存在或无权访问: {message_id}")
            if msg.role != "assistant":
                raise ValueError("仅支持对助手回答提交反馈")

            # 找到该条助手回复紧前的用户问题
            prev_user_msg = db.scalar(
                select(Message)
                .where(
                    Message.conversation_id == conv.id,
                    Message.role == "user",
                    Message.created_at <= msg.created_at,
                )
                .order_by(desc(Message.created_at))
                .limit(1)
            )
            question_text = (prev_user_msg.content if prev_user_msg else conv.title) or "（无原始问题）"

            schema_pack = "builtin"
            if conv.dataset_id:
                ds = db.get(Dataset, conv.dataset_id)
                if ds is not None and ds.workspace_id == ctx.workspace_id:
                    schema_pack = ds.schema_pack or "builtin"

            route_layer = _derive_route_layer_from_message(msg)
            answer_excerpt = (msg.content or "")[:500] or None

            existing = db.scalar(
                select(MessageFeedback).where(
                    MessageFeedback.user_id == ctx.user_id,
                    MessageFeedback.message_id == msg.id,
                )
            )
            now = _utcnow()
            if existing is not None:
                existing.rating = clean_rating
                existing.reason = clean_reason if clean_rating == "down" else None
                existing.expected_note = clean_expected if clean_rating == "down" else None
                if clean_rating == "down":
                    existing.status = "pending"
                    existing.resolved_by = None
                    existing.resolved_at = None
                else:
                    existing.status = "resolved"
                    existing.resolved_by = ctx.user_id
                    existing.resolved_at = now
                existing.question_text = question_text
                existing.answer_excerpt = answer_excerpt
                existing.original_sql = msg.sql_used
                existing.route_layer = route_layer
                db.flush()
                payload = _serialize_feedback(existing)
            else:
                fb = MessageFeedback(
                    workspace_id=ctx.workspace_id,
                    user_id=ctx.user_id,
                    conversation_id=conv.id,
                    message_id=msg.id,
                    dataset_id=conv.dataset_id,
                    schema_pack=schema_pack,
                    question_text=question_text,
                    answer_excerpt=answer_excerpt,
                    original_sql=msg.sql_used,
                    route_layer=route_layer,
                    rating=clean_rating,
                    reason=clean_reason if clean_rating == "down" else None,
                    expected_note=clean_expected if clean_rating == "down" else None,
                    status="pending" if clean_rating == "down" else "resolved",
                    resolved_by=None if clean_rating == "down" else ctx.user_id,
                    resolved_at=None if clean_rating == "down" else now,
                )
                db.add(fb)
                db.flush()
                payload = _serialize_feedback(fb)

        self.store.record_audit(
            ctx,
            "chat.feedback.submit",
            {
                "feedback_id": payload["id"],
                "message_id": message_id,
                "rating": clean_rating,
                "status": payload["status"],
            },
        )
        return payload

    def get_conversation_feedback_map(
        self,
        ctx: TenantContext,
        conversation_id: str,
    ) -> dict[str, dict[str, Any]]:
        with self.meta_db.session() as db:
            conv = db.get(Conversation, conversation_id)
            if conv is None or conv.workspace_id != ctx.workspace_id or conv.user_id != ctx.user_id:
                raise PermissionError(f"会话不存在或无权访问: {conversation_id}")
            rows = db.scalars(
                select(MessageFeedback).where(
                    MessageFeedback.conversation_id == conv.id,
                    MessageFeedback.user_id == ctx.user_id,
                )
            ).all()
            return {r.message_id: _serialize_feedback(r) for r in rows}

    def admin_list_feedback(
        self,
        ctx: TenantContext,
        *,
        status: str | None = None,
        rating: str | None = None,
        schema_pack: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        if ctx.role != "admin":
            raise PermissionError("仅管理员可执行此操作")

        safe_limit = max(1, min(int(limit or 100), 200))
        with self.meta_db.session() as db:
            stmt = select(MessageFeedback)
            if status and status.strip().lower() in _VALID_STATUSES:
                stmt = stmt.where(MessageFeedback.status == status.strip().lower())
            if rating and rating.strip().lower() in _VALID_RATINGS:
                stmt = stmt.where(MessageFeedback.rating == rating.strip().lower())
            if schema_pack and schema_pack.strip().lower() != "all":
                stmt = stmt.where(MessageFeedback.schema_pack == schema_pack.strip().lower())

            pending_first = case((MessageFeedback.status == "pending", 0), else_=1)
            stmt = stmt.order_by(pending_first.asc(), desc(MessageFeedback.updated_at)).limit(safe_limit)
            rows = db.scalars(stmt).all()

            user_ids = {r.user_id for r in rows}
            ws_ids = {r.workspace_id for r in rows}
            ds_ids = {r.dataset_id for r in rows if r.dataset_id}

            user_map = (
                {u.id: u.username for u in db.scalars(select(User).where(User.id.in_(user_ids))).all()}
                if user_ids
                else {}
            )
            ws_map = (
                {w.id: w.name for w in db.scalars(select(Workspace).where(Workspace.id.in_(ws_ids))).all()}
                if ws_ids
                else {}
            )
            ds_map = (
                {d.id: d.name for d in db.scalars(select(Dataset).where(Dataset.id.in_(ds_ids))).all()}
                if ds_ids
                else {}
            )

            return [
                _serialize_feedback(
                    r,
                    username=user_map.get(r.user_id, ""),
                    workspace_name=ws_map.get(r.workspace_id, ""),
                    dataset_name=ds_map.get(r.dataset_id, "") if r.dataset_id else None,
                )
                for r in rows
            ]

    def admin_resolve_feedback(
        self,
        ctx: TenantContext,
        feedback_id: str,
        *,
        corrected_sql: str | None = None,
        promote_to_verified: bool = False,
        title: str | None = None,
        question_pattern: str | None = None,
        aliases: Sequence[str] | None = None,
        description: str | None = None,
        bind_to_dataset: bool = False,
    ) -> dict[str, Any]:
        if ctx.role != "admin":
            raise PermissionError("仅管理员可执行此操作")

        safe_corrected: str | None = None
        if corrected_sql is not None and corrected_sql.strip():
            safe_corrected = validate_readonly_sql(corrected_sql)

        with self.meta_db.session() as db:
            fb = db.get(MessageFeedback, feedback_id)
            if fb is None:
                raise ValueError(f"反馈记录不存在: {feedback_id}")
            fb_workspace_id = fb.workspace_id
            fb_dataset_id = fb.dataset_id
            fb_schema_pack = fb.schema_pack or "builtin"
            fb_question = fb.question_text
            fb_original_sql = fb.original_sql
            fb_reason = fb.reason
            fb_expected = fb.expected_note
            target_ds_valid = False
            if fb_dataset_id:
                ds = db.get(Dataset, fb_dataset_id)
                target_ds_valid = ds is not None and ds.workspace_id == fb_workspace_id and ds.status == "ready"

        created_vq: dict[str, Any] | None = None
        if promote_to_verified:
            final_sql_raw = safe_corrected or (fb_original_sql or "").strip()
            if not final_sql_raw:
                raise ValueError("沉淀为已验证模板必须提供合法只读 SQL")
            final_sql = validate_readonly_sql(final_sql_raw)
            safe_corrected = final_sql

            # 写入反馈所属原工作空间，使提交方立即在下次问数时命中 L0 Verified Query
            target_ctx = TenantContext(
                user_id=ctx.user_id,
                workspace_id=fb_workspace_id,
                username=ctx.username,
                role=ctx.role,
            )
            target_dataset_id = (
                fb_dataset_id
                if target_ds_valid and (bind_to_dataset or fb_schema_pack == "custom")
                else None
            )
            clean_title = (title or fb_question[:60]).strip() or "修正问答模板"
            clean_pattern = (question_pattern or fb_question).strip()
            clean_desc = (description or fb_expected or fb_reason or "").strip() or None
            created_vq = self.verified_query_service.create_verified_query(
                target_ctx,
                title=clean_title,
                question_pattern=clean_pattern,
                sql_template=final_sql,
                schema_pack=fb_schema_pack,
                dataset_id=target_dataset_id,
                aliases=aliases,
                description=clean_desc,
            )

        with self.meta_db.session() as db:
            fb = db.get(MessageFeedback, feedback_id)
            if fb is None:
                raise ValueError(f"反馈记录不存在: {feedback_id}")
            if safe_corrected is not None:
                fb.corrected_sql = safe_corrected
            if created_vq is not None:
                fb.verified_query_id = created_vq["id"]
            fb.status = "resolved"
            fb.resolved_by = ctx.user_id
            fb.resolved_at = _utcnow()
            db.flush()
            fb_payload = _serialize_feedback(fb)

        self.store.record_audit(
            ctx,
            "admin.feedback.resolve",
            {
                "feedback_id": feedback_id,
                "target_workspace_id": fb_workspace_id,
                "promoted": bool(created_vq is not None),
                "verified_query_id": created_vq["id"] if created_vq else None,
            },
        )
        return {"feedback": fb_payload, "verified_query": created_vq}

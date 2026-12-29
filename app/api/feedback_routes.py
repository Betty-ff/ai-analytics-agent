"""问答反馈与管理员 Badcase 闭环路由（2C）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.api.deps import AppServices, get_current_tenant, get_services, require_admin
from app.core.tenant_context import TenantContext
from app.sql_rag.sql_guard import SQLGuardError

router = APIRouter(tags=["feedback"])


class SubmitFeedbackRequest(BaseModel):
    rating: str = Field(..., min_length=2, max_length=16)
    reason: str | None = Field(default=None, max_length=2000)
    expected_note: str | None = Field(default=None, max_length=2000)


class ResolveFeedbackRequest(BaseModel):
    corrected_sql: str | None = Field(default=None, max_length=10000)
    promote_to_verified: bool = Field(default=False)
    title: str | None = Field(default=None, max_length=200)
    question_pattern: str | None = Field(default=None, max_length=2000)
    aliases: list[str] = Field(default_factory=list)
    description: str | None = Field(default=None, max_length=2000)
    bind_to_dataset: bool = Field(default=False)


@router.post("/chat/messages/{message_id}/feedback")
def submit_message_feedback(
    message_id: str,
    body: SubmitFeedbackRequest,
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        fb = services.feedback_service.submit_feedback(
            ctx,
            message_id=message_id,
            rating=body.rating,
            reason=body.reason,
            expected_note=body.expected_note,
        )
        return {"feedback": fb}
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/conversations/{conversation_id}/feedback")
def get_conversation_feedback(
    conversation_id: str,
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        fb_map = services.feedback_service.get_conversation_feedback_map(ctx, conversation_id)
        return {"feedback_by_message": fb_map}
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.get("/admin/feedback")
def admin_list_feedback(
    status_filter: str | None = Query(default=None, alias="status"),
    rating: str | None = Query(default=None),
    schema_pack: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    ctx: TenantContext = Depends(require_admin),
    services: AppServices = Depends(get_services),
):
    try:
        items = services.feedback_service.admin_list_feedback(
            ctx,
            status=status_filter,
            rating=rating,
            schema_pack=schema_pack,
            limit=limit,
        )
        return {"feedback": items}
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.post("/admin/feedback/{feedback_id}/resolve")
def admin_resolve_feedback(
    feedback_id: str,
    body: ResolveFeedbackRequest,
    ctx: TenantContext = Depends(require_admin),
    services: AppServices = Depends(get_services),
):
    try:
        res = services.feedback_service.admin_resolve_feedback(
            ctx,
            feedback_id,
            corrected_sql=body.corrected_sql,
            promote_to_verified=body.promote_to_verified,
            title=body.title,
            question_pattern=body.question_pattern,
            aliases=body.aliases,
            description=body.description,
            bind_to_dataset=body.bind_to_dataset,
        )
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (SQLGuardError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

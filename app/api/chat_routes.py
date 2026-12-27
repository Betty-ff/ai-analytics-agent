"""智能问数与多轮会话管理路由。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import AppServices, get_current_tenant, get_services
from app.core.tenant_context import TenantContext

router = APIRouter(tags=["chat"])


class CreateConversationRequest(BaseModel):
    title: str = Field(default="新对话", max_length=200)
    dataset_id: str | None = None
    reuse_empty: bool = True


class RenameConversationRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)


class ChatAskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=4000)
    dataset_id: str | None = None
    conversation_id: str | None = None


@router.get("/conversations")
def list_conversations(
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    return {"conversations": services.chat_service.list_conversations(ctx)}


@router.post("/conversations", status_code=status.HTTP_201_CREATED)
def create_conversation(
    body: CreateConversationRequest,
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        conv = services.chat_service.create_conversation(
            ctx,
            title=body.title,
            dataset_id=body.dataset_id,
            reuse_empty=body.reuse_empty,
        )
        return {"conversation": conv}
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.patch("/conversations/{conversation_id}")
def rename_conversation(
    conversation_id: str,
    body: RenameConversationRequest,
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        services.chat_service.rename_conversation(ctx, conversation_id, body.title)
        return {"ok": True}
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.delete("/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: str,
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        services.chat_service.delete_conversation(ctx, conversation_id)
        return {"ok": True}
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.get("/conversations/{conversation_id}/messages")
def get_messages(
    conversation_id: str,
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        return {"messages": services.chat_service.get_messages(ctx, conversation_id)}
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.post("/chat/ask")
def ask_question(
    body: ChatAskRequest,
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        return services.chat_service.ask(
            ctx,
            question=body.question,
            dataset_id=body.dataset_id,
            conversation_id=body.conversation_id,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"问数执行失败: {exc}") from exc

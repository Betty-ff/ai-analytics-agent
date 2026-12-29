"""智能问数与多轮会话管理路由。"""
from __future__ import annotations

import asyncio
import json
import threading
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.deps import AppServices, get_current_tenant, get_services
from app.core.tenant_context import TenantContext

router = APIRouter(tags=["chat"])

_SSE_HEARTBEAT_SECONDS = 15.0
_STREAM_SENTINEL = object()


def _format_sse(event: str, data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False, default=str)
    return f"event: {event}\ndata: {payload}\n\n"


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


@router.post("/chat/ask/stream")
async def ask_question_stream(
    body: ChatAskRequest,
    request: Request,
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    """SSE 流式问数端点：先同步鉴权与校验归属，再流式推送 stage/delta/done/error。"""
    try:
        stream_ctx = services.chat_service.prepare_stream_context(
            ctx,
            question=body.question,
            dataset_id=body.dataset_id,
            conversation_id=body.conversation_id,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[Any] = asyncio.Queue()
    cancel_event = threading.Event()

    def _enqueue(item: Any) -> None:
        try:
            loop.call_soon_threadsafe(queue.put_nowait, item)
        except RuntimeError:
            pass

    def _worker() -> None:
        try:
            for event_name, payload in services.chat_service.ask_stream(
                ctx,
                stream_ctx,
                cancel_event=cancel_event,
            ):
                if cancel_event.is_set():
                    break
                _enqueue((event_name, payload))
        except Exception as exc:
            if not cancel_event.is_set():
                _enqueue(
                    (
                        "error",
                        {
                            "code": "stream_error",
                            "message": f"问数执行失败: {exc}",
                            "recoverable": True,
                        },
                    )
                )
        finally:
            _enqueue(_STREAM_SENTINEL)

    worker = threading.Thread(target=_worker, daemon=True)
    worker.start()

    async def _event_generator():
        try:
            while True:
                if await request.is_disconnected():
                    cancel_event.set()
                    break
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=_SSE_HEARTBEAT_SECONDS)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                if item is _STREAM_SENTINEL:
                    break
                event_name, payload = item
                yield _format_sse(event_name, payload)
        except asyncio.CancelledError:
            cancel_event.set()
            raise
        finally:
            cancel_event.set()

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream; charset=utf-8",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

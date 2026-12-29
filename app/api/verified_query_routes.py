"""已验证问答模板（Verified Queries）多租户 REST 路由。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.api.deps import AppServices, get_current_tenant, get_services
from app.core.tenant_context import TenantContext
from app.sql_rag.sql_guard import SQLGuardError

router = APIRouter(prefix="/verified-queries", tags=["verified-queries"])


class CreateVerifiedQueryRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    question_pattern: str = Field(..., min_length=1, max_length=2000)
    sql_template: str = Field(..., min_length=1, max_length=10000)
    schema_pack: str = Field(default="builtin", max_length=64)
    dataset_id: str | None = None
    aliases: list[str] = Field(default_factory=list)
    description: str | None = Field(default=None, max_length=2000)


class UpdateVerifiedQueryRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    question_pattern: str | None = Field(default=None, min_length=1, max_length=2000)
    sql_template: str | None = Field(default=None, min_length=1, max_length=10000)
    aliases: list[str] | None = None
    description: str | None = Field(default=None, max_length=2000)
    status: str | None = None


@router.get("")
def list_verified_queries(
    schema_pack: str | None = Query(default=None),
    dataset_id: str | None = Query(default=None),
    include_disabled: bool = Query(default=False),
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        items = services.verified_query_service.list_verified_queries(
            ctx,
            schema_pack=schema_pack,
            dataset_id=dataset_id,
            include_disabled=include_disabled,
        )
        return {"verified_queries": items}
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.post("", status_code=status.HTTP_201_CREATED)
def create_verified_query(
    body: CreateVerifiedQueryRequest,
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        item = services.verified_query_service.create_verified_query(
            ctx,
            title=body.title,
            question_pattern=body.question_pattern,
            sql_template=body.sql_template,
            schema_pack=body.schema_pack,
            dataset_id=body.dataset_id,
            aliases=body.aliases,
            description=body.description,
        )
        return {"verified_query": item}
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (SQLGuardError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.patch("/{query_id}")
def update_verified_query(
    query_id: str,
    body: UpdateVerifiedQueryRequest,
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        item = services.verified_query_service.update_verified_query(
            ctx,
            query_id,
            title=body.title,
            question_pattern=body.question_pattern,
            sql_template=body.sql_template,
            aliases=body.aliases,
            description=body.description,
            status=body.status,
        )
        return {"verified_query": item}
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (SQLGuardError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.delete("/{query_id}")
def delete_verified_query(
    query_id: str,
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        services.verified_query_service.delete_verified_query(ctx, query_id)
        return {"ok": True}
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

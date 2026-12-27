"""用户中心与管理员 RBAC 路由（资料、改密吊销、用量配额、审计日志、管理员用户管理）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.api.deps import AppServices, get_current_tenant, get_services, require_admin
from app.core.auth import AuthError
from app.core.tenant_context import TenantContext

router = APIRouter(tags=["account"])


class UpdateProfileRequest(BaseModel):
    display_name: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=128)


class ChangePasswordRequest(BaseModel):
    old_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


class AdminActiveRequest(BaseModel):
    is_active: bool


class AdminResetPasswordRequest(BaseModel):
    new_password: str = Field(..., min_length=8, max_length=128)


@router.get("/account/profile")
def get_profile(
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    return {"profile": services.auth_service.get_profile(ctx.user_id)}


@router.patch("/account/profile")
def update_profile(
    body: UpdateProfileRequest,
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        prof = services.auth_service.update_profile(
            ctx.user_id,
            display_name=body.display_name,
            email=body.email,
        )
        return {"profile": prof}
    except AuthError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/account/change-password")
def change_password(
    body: ChangePasswordRequest,
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        res = services.auth_service.change_password(
            ctx.user_id, body.old_password, body.new_password
        )
        return res
    except AuthError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/account/revoke-sessions")
def revoke_sessions(
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    services.auth_service.revoke_all_sessions(ctx.user_id)
    return {"ok": True}


@router.get("/account/usage")
def get_usage(
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    return {"usage": services.tenant_store.get_workspace_usage(ctx)}


@router.get("/account/audit-logs")
def list_audit_logs(
    limit: int = Query(default=25, ge=1, le=200),
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    return {"logs": services.tenant_store.list_my_audit_logs(ctx, limit=limit)}


@router.get("/admin/users")
def admin_list_users(
    ctx: TenantContext = Depends(require_admin),
    services: AppServices = Depends(get_services),
):
    try:
        return {"users": services.auth_service.admin_list_users(ctx.user_id)}
    except AuthError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.post("/admin/users/{target_user_id}/active")
def admin_set_active(
    target_user_id: str,
    body: AdminActiveRequest,
    ctx: TenantContext = Depends(require_admin),
    services: AppServices = Depends(get_services),
):
    try:
        services.auth_service.admin_set_active(ctx.user_id, target_user_id, body.is_active)
        return {"ok": True}
    except AuthError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/admin/users/{target_user_id}/reset-password")
def admin_reset_password(
    target_user_id: str,
    body: AdminResetPasswordRequest,
    ctx: TenantContext = Depends(require_admin),
    services: AppServices = Depends(get_services),
):
    try:
        services.auth_service.admin_reset_password(ctx.user_id, target_user_id, body.new_password)
        return {"ok": True}
    except AuthError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

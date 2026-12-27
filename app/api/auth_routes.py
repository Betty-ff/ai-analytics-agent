"""认证路由：注册、登录、当前身份与退出。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import AppServices, get_current_tenant, get_services, to_tenant_context
from app.core.auth import AuthError
from app.core.tenant_context import TenantContext

router = APIRouter(prefix="/auth", tags=["auth"])


class AuthCredentials(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(body: AuthCredentials, services: AppServices = Depends(get_services)):
    try:
        services.auth_service.register(body.username, body.password)
        res = services.auth_service.login(body.username, body.password)
    except AuthError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    ctx = to_tenant_context(services.auth_service.authenticate_token(res["token"]))
    builtin_ds = services.tenant_store.ensure_builtin_dataset(ctx)
    return {**res, "default_dataset_id": builtin_ds["id"]}


@router.post("/login")
def login(body: AuthCredentials, services: AppServices = Depends(get_services)):
    try:
        res = services.auth_service.login(body.username, body.password)
    except AuthError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    ctx = to_tenant_context(services.auth_service.authenticate_token(res["token"]))
    builtin_ds = services.tenant_store.ensure_builtin_dataset(ctx)
    return {**res, "default_dataset_id": builtin_ds["id"]}


@router.get("/me")
def me(
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    profile = services.auth_service.get_profile(ctx.user_id)
    builtin_ds = services.tenant_store.ensure_builtin_dataset(ctx)
    return {
        "user": profile,
        "workspace_id": ctx.workspace_id,
        "default_dataset_id": builtin_ds["id"],
    }


@router.post("/logout")
def logout(
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    services.tenant_store.record_audit(ctx, "auth.logout", {"username": ctx.username})
    return {"ok": True}

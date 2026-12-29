"""FastAPI 依赖注入容器与多租户鉴权守卫。

所有受保护业务路由必须通过 ``Depends(get_current_tenant)`` 鉴权，
强制调用 ``AuthService.authenticate_token(token)``（校验 HMAC 签名、exp、
is_active、token_version 与 workspace 归属），严禁信任前端传入的裸
``workspace_id`` 或 ``user_id``。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from fastapi import Depends, Header, HTTPException, Request, status

from app.core.artifact_store import ArtifactStore
from app.core.auth import AuthError, AuthService
from app.core.meta_db import MetaDatabase
from app.core.tenant_context import TenantContext, TenantStore
from app.services.chat_service import ChatService
from app.services.dataset_service import DatasetService
from app.services.feedback_service import FeedbackService
from app.services.job_service import JobService
from app.services.overview_service import OverviewService
from app.services.report_service import ReportService
from app.services.verified_query_service import VerifiedQueryService


@dataclass
class AppServices:
    meta_db: MetaDatabase
    auth_service: AuthService
    artifact_store: ArtifactStore
    tenant_store: TenantStore
    dataset_service: DatasetService
    overview_service: OverviewService
    chat_service: ChatService
    report_service: ReportService
    job_service: JobService
    verified_query_service: VerifiedQueryService
    feedback_service: FeedbackService


def get_services(request: Request) -> AppServices:
    services: Optional[AppServices] = getattr(request.app.state, "services", None)
    if services is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="服务尚未初始化完成",
        )
    return services


def _extract_bearer_token(authorization: str | None) -> str:
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="缺少 Authorization Bearer 令牌",
            headers={"WWW-Authenticate": "Bearer"},
        )
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization 头格式必须为 Bearer <token>",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return parts[1].strip()


def to_tenant_context(info: dict) -> TenantContext:
    return TenantContext(
        user_id=info["user_id"],
        workspace_id=info["workspace_id"],
        username=info.get("username", ""),
        role=info.get("role", "member"),
    )


def get_current_tenant(
    authorization: str | None = Header(default=None),
    services: AppServices = Depends(get_services),
) -> TenantContext:
    """统一多租户验签依赖：仅从已验签 Token 派生 TenantContext。"""
    token = _extract_bearer_token(authorization)
    try:
        info = services.auth_service.authenticate_token(token)
    except AuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    return to_tenant_context(info)


def require_admin(
    ctx: TenantContext = Depends(get_current_tenant),
) -> TenantContext:
    """管理员角色守卫。"""
    if ctx.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="仅管理员可执行此操作",
        )
    return ctx

"""异步任务查询与取消路由（M3.2）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import AppServices, get_current_tenant, get_services
from app.core.tenant_context import TenantContext

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("")
def list_jobs(
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    return {"jobs": services.job_service.list_jobs(ctx)}


@router.get("/{job_id}")
def get_job(
    job_id: str,
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        return {"job": services.job_service.get_job(ctx, job_id)}
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.post("/{job_id}/cancel")
def cancel_job(
    job_id: str,
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        return {"job": services.job_service.cancel_job(ctx, job_id)}
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

"""经营总览与多维 OLAP 切片路由。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from app.api.deps import AppServices, get_current_tenant, get_services
from app.core.tenant_context import TenantContext

router = APIRouter(prefix="/overview", tags=["overview"])


class OlapSceneRequest(BaseModel):
    dataset_id: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    time_grain: str = "month"
    channel: str | None = None
    region: str | None = None
    category: str | None = None


@router.get("/dashboard")
def get_dashboard(
    dataset_id: str | None = Query(default=None),
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        return services.overview_service.get_dashboard(ctx, dataset_id=dataset_id)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/filters")
def get_filters(
    dataset_id: str | None = Query(default=None),
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        return services.overview_service.get_filter_options(ctx, dataset_id=dataset_id)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenes")
def query_scenes(
    body: OlapSceneRequest,
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        return services.overview_service.query_scenes(
            ctx,
            dataset_id=body.dataset_id,
            date_from=body.date_from,
            date_to=body.date_to,
            time_grain=body.time_grain,
            channel=body.channel,
            region=body.region,
            category=body.category,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

"""分析报告生成、历史列表、鉴权下载与安全预览路由。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel

from app.api.deps import AppServices, get_current_tenant, get_services
from app.core.tenant_context import TenantContext

router = APIRouter(prefix="/reports", tags=["reports"])


class GenerateReportRequest(BaseModel):
    dataset_id: str | None = None
    sections: list[str] | None = None
    use_llm: bool = True
    force_refresh: bool = False
    async_mode: bool = False


@router.get("/sections")
def list_sections(
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    _ = ctx
    return {"sections": services.report_service.list_sections()}


@router.get("")
def list_reports(
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    return {"reports": services.report_service.list_reports(ctx)}


@router.post("/generate")
def generate_report(
    body: GenerateReportRequest,
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    if body.async_mode:
        # 先验证 dataset 归属当前租户再入队，防止越权提交
        if body.dataset_id:
            try:
                services.tenant_store.get_dataset(ctx, body.dataset_id)
            except PermissionError as exc:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

        def _worker(token, progress_cb):
            res = services.report_service.generate_report(
                ctx,
                dataset_id=body.dataset_id,
                sections=body.sections,
                use_llm=body.use_llm,
                force_refresh=body.force_refresh,
                progress_callback=progress_cb,
                cancel_check=token.is_cancelled,
            )
            # 异步任务结果仅存轻量元数据，完整 HTML 通过鉴权 /preview 接口拉取
            return {k: v for k, v in res.items() if k != "html"}

        job = services.job_service.submit_job(
            ctx,
            job_type="report_generate",
            worker_fn=_worker,
        )
        return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content={"job": job})

    try:
        return services.report_service.generate_report(
            ctx,
            dataset_id=body.dataset_id,
            sections=body.sections,
            use_llm=body.use_llm,
            force_refresh=body.force_refresh,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/{report_id}/download")
def download_report(
    report_id: str,
    format: str = Query(default="pdf", pattern="^(pdf|md|html)$"),
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        file_path, media_type, filename = services.report_service.resolve_report_file(
            ctx, report_id, fmt=format
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return FileResponse(
        path=str(file_path),
        media_type=media_type,
        filename=filename,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )


@router.get("/{report_id}/preview")
def preview_report(
    report_id: str,
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        file_path, _, _ = services.report_service.resolve_report_file(ctx, report_id, fmt="html")
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return HTMLResponse(
        content=file_path.read_text(encoding="utf-8"),
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox allow-same-origin",
        },
    )


@router.delete("/{report_id}")
def delete_report(
    report_id: str,
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        services.report_service.delete_report(ctx, report_id)
        return {"ok": True}
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

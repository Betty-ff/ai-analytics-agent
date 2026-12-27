"""数据集管理与流式上传路由（含 MAX_UPLOAD_MB 413 限流与异步 202 支持）。"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import JSONResponse

from app import config
from app.api.deps import AppServices, get_current_tenant, get_services
from app.core.tenant_context import TenantContext
from app.services.dataset_service import preview_csv_columns

router = APIRouter(prefix="/datasets", tags=["datasets"])


async def _stream_upload_to_temp(upload: UploadFile, max_bytes: int) -> Path:
    """流式落盘上传 CSV 并在超出 MAX_UPLOAD_MB 时立即中断删除返回 413。"""
    suffix = Path(upload.filename or "upload.csv").suffix or ".csv"
    tmp_dir = Path(os.environ.get("STORAGE_ROOT", config.STORAGE_ROOT)) / "tmp_uploads"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="csv_", suffix=suffix, dir=str(tmp_dir))
    os.close(fd)
    tmp_path = Path(tmp_name)
    total = 0
    try:
        with tmp_path.open("wb") as out:
            while True:
                chunk = await upload.read(256 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail=f"上传文件超过上限（最大允许 {max_bytes // (1024 * 1024)} MB）",
                    )
                out.write(chunk)
        if total == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="上传文件为空",
            )
        return tmp_path
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


@router.get("")
def list_datasets(
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    return {"datasets": services.dataset_service.list_datasets(ctx)}


@router.post("/builtin")
def restore_builtin_dataset(
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    ds = services.dataset_service.ensure_builtin(ctx)
    return {"dataset": ds}


@router.post("/preview")
async def preview_upload(
    file: UploadFile = File(...),
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    _ = ctx, services
    max_mb = int(os.environ.get("MAX_UPLOAD_MB", str(config.MAX_UPLOAD_MB)))
    tmp_path = await _stream_upload_to_temp(file, max_mb * 1024 * 1024)
    try:
        info = preview_csv_columns(tmp_path)
        return {"filename": file.filename or "upload.csv", **info}
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"CSV 解析失败: {exc}") from exc
    finally:
        tmp_path.unlink(missing_ok=True)


@router.post("/upload")
async def upload_dataset(
    file: UploadFile = File(...),
    column_overrides: str = Form(default="{}"),
    time_budget: int | None = Form(default=None),
    async_mode: bool = Query(default=False),
    ctx: TenantContext = Depends(get_current_tenant),
    services: AppServices = Depends(get_services),
):
    try:
        overrides = json.loads(column_overrides) if column_overrides else {}
        if not isinstance(overrides, dict):
            raise ValueError("column_overrides 必须为 JSON 对象")
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    max_mb = int(os.environ.get("MAX_UPLOAD_MB", str(config.MAX_UPLOAD_MB)))
    tmp_path = await _stream_upload_to_temp(file, max_mb * 1024 * 1024)
    filename = file.filename or "uploaded.csv"

    if async_mode:
        def _worker(token, progress_cb):
            try:
                return services.dataset_service.run_upload_pipeline(
                    ctx,
                    csv_path=tmp_path,
                    original_filename=filename,
                    column_overrides=overrides,
                    time_budget=time_budget,
                    progress_callback=progress_cb,
                    cancel_check=token.is_cancelled,
                )
            finally:
                tmp_path.unlink(missing_ok=True)

        job = services.job_service.submit_job(
            ctx,
            job_type="dataset_etl",
            worker_fn=_worker,
            use_automl_limit=True,
        )
        return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content={"job": job})

    try:
        res = services.dataset_service.run_upload_pipeline(
            ctx,
            csv_path=tmp_path,
            original_filename=filename,
            column_overrides=overrides,
            time_budget=time_budget,
        )
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"分析管道执行失败: {exc}") from exc
    finally:
        tmp_path.unlink(missing_ok=True)

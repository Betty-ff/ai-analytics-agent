"""FastAPI ASGI 入口（Phase 3 M3.1–M3.4）。

特性：
- 通过 FastAPI ``lifespan`` 初始化全部单例（零模块导入期副作用、零无锁全局懒初始化）；
- ``APP_ENV=production`` 下缺失 ``AUTH_SECRET_KEY`` 启动即失败（Fail-Fast）；
- 启动时执行 ``JobService.reconcile_orphaned_jobs()`` 清理重启遗留孤儿任务；
- 暴露 ``/health``（存活探针）、``/ready``（就绪探针，联动 MetaDB + ArtifactStore + LLM 健康检查）；
- 严禁静态暴露 ``storage/workspaces/``，仅托管构建后的独立前端 ``frontend/dist``。
"""
from __future__ import annotations

import mimetypes
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

# Windows 注册表常将 .js 映射为 text/plain，导致浏览器拒载 ES Module 脚本而白屏
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/javascript", ".mjs")
mimetypes.add_type("text/css", ".css")

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app import config
from app.api import (
    account_routes,
    auth_routes,
    chat_routes,
    dataset_routes,
    feedback_routes,
    job_routes,
    overview_routes,
    report_routes,
    verified_query_routes,
)
from app.api.deps import AppServices
from app.core.artifact_store import ArtifactStore, create_artifact_store
from app.core.auth import AuthService
from app.core.meta_db import MetaDatabase
from app.core.tenant_context import TenantStore
from app.services.chat_service import ChatService
from app.services.dataset_service import DatasetService
from app.services.feedback_service import FeedbackService
from app.services.job_service import JobService
from app.services.overview_service import OverviewService
from app.services.report_service import ReportService
from app.services.verified_query_service import VerifiedQueryService
from app.sql_rag.ollama_model import check_llm_health


# 严禁回退至 SPA index.html 的保留路径首段（保护 API、静态资源、文档、探针与存储区）
_SPA_RESERVED_PREFIXES = frozenset(
    {"api", "assets", "docs", "redoc", "openapi.json", "health", "ready", "storage"}
)


def _validate_production_security(secret_key: str | None = None) -> None:
    env = os.environ.get("APP_ENV", config.APP_ENV).strip().lower()
    effective_secret = secret_key if secret_key is not None else os.environ.get("AUTH_SECRET_KEY", "").strip()
    if env == "production" and not effective_secret:
        raise RuntimeError(
            "FATAL: APP_ENV=production 下必须配置固定高熵环境变量 AUTH_SECRET_KEY，拒绝使用进程临时密钥启动。"
        )


def create_app(
    *,
    meta_db_url: str | None = None,
    tenant_root: str | Path | None = None,
    secret_key: str | None = None,
    artifact_store: ArtifactStore | None = None,
    cors_origins: list[str] | None = None,
) -> FastAPI:
    """构造 FastAPI 应用实例（便于测试注入独立临时库与沙箱目录）。"""
    _validate_production_security(secret_key=secret_key)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        meta_db = MetaDatabase(db_url=meta_db_url)
        auth_service = AuthService(meta_db, secret_key=secret_key)
        store_backend = artifact_store or create_artifact_store(local_root=tenant_root)
        tenant_store = TenantStore(meta_db, tenant_root=tenant_root)
        dataset_service = DatasetService(tenant_store, artifact_store=store_backend)
        overview_service = OverviewService(tenant_store)
        verified_query_service = VerifiedQueryService(tenant_store)
        feedback_service = FeedbackService(tenant_store, verified_query_service)
        chat_service = ChatService(tenant_store, verified_query_service=verified_query_service)
        report_service = ReportService(tenant_store, artifact_store=store_backend)
        job_service = JobService(meta_db)
        job_service.reconcile_orphaned_jobs()

        application.state.services = AppServices(
            meta_db=meta_db,
            auth_service=auth_service,
            artifact_store=store_backend,
            tenant_store=tenant_store,
            dataset_service=dataset_service,
            overview_service=overview_service,
            chat_service=chat_service,
            report_service=report_service,
            job_service=job_service,
            verified_query_service=verified_query_service,
            feedback_service=feedback_service,
        )
        try:
            yield
        finally:
            job_service.shutdown(wait=False)
            meta_db.engine.dispose()

    application = FastAPI(
        title="电商 AI 数据分析平台 API",
        version="3.0.0",
        description="多租户电商 AI 问数、OLAP 经营总览、AutoML 数据管道与分析报告 REST API",
        lifespan=lifespan,
    )

    allowed_origins = cors_origins if cors_origins is not None else list(config.CORS_ALLOWED_ORIGINS)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    # 版本化 API 路由
    api_prefix = "/api/v1"
    application.include_router(auth_routes.router, prefix=api_prefix)
    application.include_router(dataset_routes.router, prefix=api_prefix)
    application.include_router(overview_routes.router, prefix=api_prefix)
    application.include_router(chat_routes.router, prefix=api_prefix)
    application.include_router(report_routes.router, prefix=api_prefix)
    application.include_router(job_routes.router, prefix=api_prefix)
    application.include_router(account_routes.router, prefix=api_prefix)
    application.include_router(verified_query_routes.router, prefix=api_prefix)
    application.include_router(feedback_routes.router, prefix=api_prefix)

    @application.get("/health", tags=["ops"])
    def health() -> dict[str, Any]:
        return {"status": "ok", "env": os.environ.get("APP_ENV", config.APP_ENV)}

    @application.get("/ready", tags=["ops"])
    def ready(check_llm: bool = False) -> JSONResponse:
        services: AppServices | None = getattr(application.state, "services", None)
        if services is None:
            return JSONResponse(status_code=503, content={"ready": False, "reason": "uninitialized"})

        db_ok = False
        db_err = ""
        try:
            with services.meta_db.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            db_ok = True
        except Exception as exc:
            db_err = str(exc)

        storage_health = services.artifact_store.health_check()
        llm_health = check_llm_health(timeout=3.0) if check_llm else {"ok": True, "skipped": True}
        overall = bool(db_ok and storage_health.get("ok") and (llm_health.get("ok") or not check_llm))
        payload = {
            "ready": overall,
            "meta_db": {"ok": db_ok, "error": db_err},
            "artifact_store": storage_health,
            "llm": llm_health,
        }
        return JSONResponse(status_code=200 if overall else 503, content=payload)

    # 托管独立 React SPA 构建产物（仅限 frontend/dist，严禁静态暴露 storage/workspaces/）
    dist_dir = Path(config.BASE_DIR) / "frontend" / "dist"
    if dist_dir.is_dir():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            application.mount("/assets", StaticFiles(directory=str(assets_dir)), name="spa-assets")

        @application.get("/", include_in_schema=False)
        def serve_spa_root():
            index_file = dist_dir / "index.html"
            if index_file.exists():
                return FileResponse(str(index_file))
            return JSONResponse({"service": "ai-analytics-agent", "docs": "/docs"})

        @application.get("/{full_path:path}", include_in_schema=False)
        def serve_spa_fallback(full_path: str):
            first_segment = full_path.lstrip("/").split("/", 1)[0].lower()
            if first_segment in _SPA_RESERVED_PREFIXES:
                raise HTTPException(status_code=404, detail="Not Found")
            index_file = dist_dir / "index.html"
            if index_file.exists():
                return FileResponse(str(index_file))
            raise HTTPException(status_code=404, detail="SPA index not found")

    return application


app = create_app()

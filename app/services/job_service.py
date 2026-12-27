"""基于 jobs 表的异步任务队列、取消检查点与崩溃恢复对账（M3.2）。

支持通过 ``JOB_BACKEND=thread|celery`` 切换执行后端：
- 默认 ``thread``：有界 ``ThreadPoolExecutor`` + ``MAX_CONCURRENT_AUTOML_JOBS`` 信号量；
- ``celery``：预留分布式 Celery + Redis 协议适配接口（实现同一 ``JobExecutor`` 协议）。
"""
from __future__ import annotations

import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Callable, Protocol

from sqlalchemy import desc, select

from app import config
from app.core.meta_db import Dataset, Job, MetaDatabase, ReportRecord
from app.core.tenant_context import TenantContext


class CancellationToken:
    """线程安全任务取消令牌。"""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    def is_cancelled(self) -> bool:
        return self._event.is_set()


class JobExecutor(Protocol):
    """异步任务执行器协议（ThreadPool / Celery 共享契约）。"""

    def submit(
        self,
        job_id: str,
        fn: Callable[[CancellationToken, Callable[[float, str], None]], Any],
    ) -> None: ...

    def cancel(self, job_id: str) -> bool: ...
    def shutdown(self, wait: bool = False) -> None: ...


class ThreadPoolJobExecutor:
    """单机多 Worker 有界线程池执行器。"""

    def __init__(self, max_workers: int = 4) -> None:
        self._pool = ThreadPoolExecutor(max_workers=max(1, int(max_workers)), thread_name_prefix="analytics-job")
        self._lock = threading.Lock()
        self._tokens: dict[str, CancellationToken] = {}

    def submit(
        self,
        job_id: str,
        fn: Callable[[CancellationToken, Callable[[float, str], None]], Any],
    ) -> None:
        token = CancellationToken()
        with self._lock:
            self._tokens[job_id] = token

        def _wrapped() -> None:
            try:
                fn(token)
            finally:
                with self._lock:
                    self._tokens.pop(job_id, None)

        self._pool.submit(_wrapped)

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            tok = self._tokens.get(job_id)
            if tok is not None:
                tok.cancel()
                return True
        return False

    def shutdown(self, wait: bool = False) -> None:
        self._pool.shutdown(wait=wait)


def _job_to_dict(job: Job) -> dict[str, Any]:
    result_data = None
    if job.result_ref:
        try:
            result_data = json.loads(job.result_ref)
        except Exception:
            result_data = job.result_ref
    return {
        "id": job.id,
        "workspace_id": job.workspace_id,
        "user_id": job.user_id,
        "job_type": job.job_type,
        "status": job.status,
        "progress": float(job.progress or 0.0),
        "result": result_data,
        "error_msg": job.error_msg or "",
        "created_at": job.created_at.isoformat() if job.created_at else "",
        "updated_at": job.updated_at.isoformat() if job.updated_at else "",
    }


class JobService:
    """基于 MetaDatabase.jobs 表的异步长任务编排与崩溃恢复服务。"""

    def __init__(
        self,
        meta_db: MetaDatabase,
        *,
        executor: JobExecutor | None = None,
        max_workers: int = 4,
        max_concurrent_automl: int | None = None,
    ) -> None:
        self.meta_db = meta_db
        self.executor = executor or ThreadPoolJobExecutor(max_workers=max_workers)
        automl_cap = int(
            max_concurrent_automl
            if max_concurrent_automl is not None
            else os.environ.get("MAX_CONCURRENT_AUTOML_JOBS", str(config.MAX_CONCURRENT_AUTOML_JOBS))
        )
        self._automl_sem = threading.BoundedSemaphore(max(1, automl_cap))

    def reconcile_orphaned_jobs(self) -> int:
        """FastAPI 启动对账：将服务重启遗留的 pending/running 孤儿任务标为 failed。"""
        interrupted_msg = "服务重启导致任务中断，请重新提交"
        recovered = 0
        with self.meta_db.session() as db:
            orphans = db.scalars(
                select(Job).where(Job.status.in_(("pending", "running")))
            ).all()
            for j in orphans:
                j.status = "failed"
                j.error_msg = interrupted_msg
                j.updated_at = datetime.now(timezone.utc)
                recovered += 1

            # 同步清理未就绪的 Dataset / ReportRecord
            pending_ds = db.scalars(
                select(Dataset).where(Dataset.status.in_(("pending", "running")))
            ).all()
            for ds in pending_ds:
                ds.status = "failed"

            pending_rep = db.scalars(
                select(ReportRecord).where(ReportRecord.status.in_(("pending", "running")))
            ).all()
            for rep in pending_rep:
                rep.status = "failed"
        return recovered

    def submit_job(
        self,
        ctx: TenantContext,
        *,
        job_type: str,
        worker_fn: Callable[[CancellationToken, Callable[[float, str], None]], dict[str, Any]],
        use_automl_limit: bool = False,
    ) -> dict[str, Any]:
        """创建 pending 任务记录并在后台异步执行，立即返回 job 字典（<200ms）。"""
        with self.meta_db.session() as db:
            job = Job(
                workspace_id=ctx.workspace_id,
                user_id=ctx.user_id,
                job_type=job_type,
                status="pending",
                progress=0.0,
            )
            db.add(job)
            db.flush()
            job_id = job.id
            snapshot = _job_to_dict(job)

        def _update_progress(progress: float, _msg: str = "") -> None:
            p = max(0.0, min(1.0, float(progress)))
            with self.meta_db.session() as db:
                rec = db.get(Job, job_id)
                if rec is not None and rec.status in ("pending", "running"):
                    rec.progress = p
                    rec.updated_at = datetime.now(timezone.utc)

        def _run(token: CancellationToken) -> None:
            if token.is_cancelled():
                self._mark_status(job_id, "cancelled", error_msg="任务已被用户取消")
                return
            self._mark_status(job_id, "running", progress=0.05)
            acquired = False
            try:
                if use_automl_limit:
                    self._automl_sem.acquire()
                    acquired = True
                if token.is_cancelled():
                    self._mark_status(job_id, "cancelled", error_msg="任务已被用户取消")
                    return
                res = worker_fn(token, _update_progress)
                if token.is_cancelled():
                    self._mark_status(job_id, "cancelled", error_msg="任务已被用户取消")
                    return
                self._mark_status(
                    job_id,
                    "succeeded",
                    progress=1.0,
                    result_ref=json.dumps(res, ensure_ascii=False),
                )
            except Exception as exc:
                status = "cancelled" if token.is_cancelled() else "failed"
                self._mark_status(job_id, status, error_msg=str(exc))
            finally:
                if acquired:
                    self._automl_sem.release()

        self.executor.submit(job_id, _run)
        return snapshot

    def _mark_status(
        self,
        job_id: str,
        status: str,
        *,
        progress: float | None = None,
        result_ref: str | None = None,
        error_msg: str | None = None,
    ) -> None:
        with self.meta_db.session() as db:
            rec = db.get(Job, job_id)
            if rec is None:
                return
            rec.status = status
            if progress is not None:
                rec.progress = float(progress)
            if result_ref is not None:
                rec.result_ref = result_ref
            if error_msg is not None:
                rec.error_msg = error_msg
            rec.updated_at = datetime.now(timezone.utc)

    def get_job(self, ctx: TenantContext, job_id: str) -> dict[str, Any]:
        with self.meta_db.session() as db:
            rec = db.get(Job, job_id)
            if rec is None or rec.workspace_id != ctx.workspace_id or rec.user_id != ctx.user_id:
                raise PermissionError(f"任务不存在或无权访问: {job_id}")
            return _job_to_dict(rec)

    def list_jobs(self, ctx: TenantContext, *, limit: int = 30) -> list[dict[str, Any]]:
        with self.meta_db.session() as db:
            rows = db.scalars(
                select(Job)
                .where(Job.workspace_id == ctx.workspace_id, Job.user_id == ctx.user_id)
                .order_by(desc(Job.created_at))
                .limit(limit)
            ).all()
            return [_job_to_dict(j) for j in rows]

    def cancel_job(self, ctx: TenantContext, job_id: str) -> dict[str, Any]:
        with self.meta_db.session() as db:
            rec = db.get(Job, job_id)
            if rec is None or rec.workspace_id != ctx.workspace_id or rec.user_id != ctx.user_id:
                raise PermissionError(f"任务不存在或无权访问: {job_id}")
            if rec.status in ("succeeded", "failed", "cancelled"):
                return _job_to_dict(rec)
            self.executor.cancel(job_id)
            rec.status = "cancelled"
            rec.error_msg = "任务已被用户取消"
            rec.updated_at = datetime.now(timezone.utc)
            db.flush()
            return _job_to_dict(rec)

    def shutdown(self, wait: bool = False) -> None:
        self.executor.shutdown(wait=wait)

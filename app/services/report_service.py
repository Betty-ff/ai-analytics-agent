"""多租户报告生成、缓存命中、鉴权下载与失败清理服务。"""
from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import select

from app.analytics.report_module import REPORT_SECTIONS, generate_full_report
from app.core.artifact_store import ArtifactStore
from app.core.meta_db import ReportRecord
from app.core.tenant_context import TenantContext, TenantStore, compute_report_cache_key


class ReportService:
    """多租户分析报告服务（带 workspace 强校验下载与失败目录清理）。"""

    def __init__(
        self,
        store: TenantStore,
        artifact_store: ArtifactStore | None = None,
    ) -> None:
        self.store = store
        self.artifact_store = artifact_store

    def list_reports(self, ctx: TenantContext) -> list[dict[str, Any]]:
        return self.store.list_reports(ctx)

    def list_sections(self) -> list[dict[str, Any]]:
        return list(REPORT_SECTIONS)

    def generate_report(
        self,
        ctx: TenantContext,
        *,
        dataset_id: str | None = None,
        sections: list[str] | None = None,
        use_llm: bool = True,
        force_refresh: bool = False,
        progress_callback: Callable[[float, str], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        selected = [s for s in (sections or [x["key"] for x in REPORT_SECTIONS if x.get("default")]) if s]
        if not selected:
            raise ValueError("请至少选择一个报告章节")

        ds = self.store.get_dataset(ctx, dataset_id) if dataset_id else self.store.ensure_builtin_dataset(ctx)
        cache_key = compute_report_cache_key(
            dataset_version_hash=ds["version_hash"],
            sections=selected,
            use_llm=bool(use_llm),
        )
        if not force_refresh:
            cached = self.store.find_cached_report(ctx, cache_key)
            if cached is not None:
                html_content = ""
                if cached.get("html_path") and os.path.exists(cached["html_path"]):
                    html_content = Path(cached["html_path"]).read_text(encoding="utf-8")
                return {
                    "report_id": cached["id"],
                    "dataset_id": cached.get("dataset_id") or ds["id"],
                    "cached": True,
                    "created_at": cached.get("created_at", ""),
                    "html": html_content,
                    "has_pdf": bool(cached.get("pdf_path") and os.path.exists(cached["pdf_path"])),
                    "has_md": bool(cached.get("md_path") and os.path.exists(cached["md_path"])),
                    "has_html": bool(cached.get("html_path") and os.path.exists(cached["html_path"])),
                }

        def _check_cancel() -> None:
            if cancel_check and cancel_check():
                raise RuntimeError("报告任务已被用户取消")

        report_id = uuid.uuid4().hex
        out_dir = ctx.report_dir(report_id, root=self.store.tenant_root)
        out_dir.mkdir(parents=True, exist_ok=True)
        progress_lines: list[str] = []

        def _cb(msg: str) -> None:
            progress_lines.append(msg)
            _check_cancel()
            if progress_callback:
                if "图表" in msg:
                    progress_callback(0.35, msg)
                elif "叙事" in msg:
                    progress_callback(0.6, msg)
                elif "PDF" in msg:
                    progress_callback(0.8, msg)
                elif "HTML" in msg:
                    progress_callback(0.95, msg)

        try:
            _check_cancel()
            if progress_callback:
                progress_callback(0.1, "开始采集报告分析数据")
            result = generate_full_report(
                data_dir=ds["artifacts_dir"],
                output_dir=str(out_dir),
                sections=selected,
                use_llm=bool(use_llm),
                progress_callback=_cb,
                db_path=ds["db_path"],
            )
            _check_cancel()

            if self.artifact_store is not None and not hasattr(self.artifact_store, "root"):
                for item in out_dir.rglob("*"):
                    if item.is_file():
                        rel = item.relative_to(out_dir).as_posix()
                        key = f"{ctx.workspace_id}/reports/{report_id}/{rel}"
                        self.artifact_store.put_file(key, item)

            saved = self.store.save_report_record(
                ctx,
                dataset_id=ds["id"],
                sections=selected,
                use_llm=bool(use_llm),
                cache_key=cache_key,
                pdf_path=result.get("pdf_path"),
                md_path=result.get("markdown_path"),
                html_path=result.get("html_path"),
            )
            self.store.record_audit(
                ctx,
                "report.generate",
                {"report_id": saved["id"], "dataset_id": ds["id"], "cache_key": cache_key},
            )
            if progress_callback:
                progress_callback(1.0, "报告生成完成")
            return {
                "report_id": saved["id"],
                "dataset_id": ds["id"],
                "cached": False,
                "created_at": saved.get("created_at", ""),
                "html": result.get("html", ""),
                "has_pdf": bool(result.get("pdf_path") and os.path.exists(result["pdf_path"])),
                "has_md": bool(result.get("markdown_path") and os.path.exists(result["markdown_path"])),
                "has_html": bool(result.get("html_path") and os.path.exists(result["html_path"])),
                "logs": progress_lines,
            }
        except Exception:
            if out_dir.exists():
                shutil.rmtree(out_dir, ignore_errors=True)
            raise

    def resolve_report_file(
        self,
        ctx: TenantContext,
        report_id: str,
        fmt: str = "pdf",
    ) -> tuple[Path, str, str]:
        """强校验 workspace 归属并返回 (文件路径, media_type, 下载文件名)。"""
        fmt_norm = (fmt or "pdf").strip().lower()
        if fmt_norm not in {"pdf", "md", "html"}:
            raise ValueError(f"不支持的报告格式: {fmt}")

        with self.store.meta_db.session() as db:
            rec = db.scalar(select(ReportRecord).where(ReportRecord.id == report_id))
            if rec is None or rec.workspace_id != ctx.workspace_id:
                raise PermissionError(f"报告不存在或无权访问: {report_id}")
            path_map = {
                "pdf": (rec.pdf_path, "application/pdf", f"analysis_report_{report_id[:8]}.pdf"),
                "md": (rec.md_path, "text/markdown; charset=utf-8", f"analysis_report_{report_id[:8]}.md"),
                "html": (rec.html_path, "text/html; charset=utf-8", f"analysis_report_{report_id[:8]}.html"),
            }
            raw_path, media_type, filename = path_map[fmt_norm]

        if not raw_path or not os.path.exists(raw_path):
            raise FileNotFoundError(f"报告文件不存在（格式 {fmt_norm}）")
        return Path(raw_path).resolve(), media_type, filename

    def delete_report(self, ctx: TenantContext, report_id: str) -> None:
        self.store.delete_report(ctx, report_id)

"""多租户上下文与数据隔离仓储（替代全局 _using_dynamic 路径切换）。

所有业务对象（Dataset / Conversation / Message / ReportRecord）的读写都强制
绑定 ``TenantContext(user_id, workspace_id, ...)``，并对租户沙箱目录做路径穿越防护。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import desc, select

from app import config
from app.core.meta_db import AuditLog, Conversation, Dataset, Message, MetaDatabase, ReportRecord

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_BASE_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_TENANT_ROOT = Path(os.environ.get("STORAGE_ROOT", str(_BASE_DIR / "storage"))) / "workspaces"


def _validate_safe_id(value: str, label: str) -> str:
    if not isinstance(value, str) or not _SAFE_ID_RE.fullmatch(value):
        raise ValueError(f"非法的 {label}: {value!r}")
    return value


def resolve_tenant_dir(
    root: str | Path,
    workspace_id: str,
    *parts: str,
) -> Path:
    """安全解析租户沙箱目录，拦截任何路径穿越尝试。"""
    wid = _validate_safe_id(workspace_id, "workspace_id")
    safe_parts = [_validate_safe_id(p, "path_segment") for p in parts]
    base = Path(root).resolve()
    target = (base / wid / Path(*safe_parts)).resolve() if safe_parts else (base / wid).resolve()
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise PermissionError("检测到越界路径访问") from exc
    return target


def compute_report_cache_key(
    *,
    dataset_version_hash: str,
    sections: list[str] | tuple[str, ...],
    use_llm: bool,
    template_version: str = "v1",
) -> str:
    """生成报告缓存键：SHA256(数据指纹 + 排序章节 + 是否用 LLM + 模板版本)。"""
    raw = json.dumps(
        {
            "dataset_version_hash": dataset_version_hash,
            "sections": sorted(set(sections)),
            "use_llm": bool(use_llm),
            "template_version": template_version,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class TenantContext:
    user_id: str
    workspace_id: str
    username: str = ""
    role: str = "member"
    dataset_id: str | None = None

    def dataset_dir(self, dataset_id: str | None = None, root: str | Path = DEFAULT_TENANT_ROOT) -> Path:
        did = dataset_id or self.dataset_id
        if not did:
            raise ValueError("缺少 dataset_id")
        return resolve_tenant_dir(root, self.workspace_id, "datasets", did)

    def report_dir(self, report_id: str, root: str | Path = DEFAULT_TENANT_ROOT) -> Path:
        return resolve_tenant_dir(root, self.workspace_id, "reports", report_id)


class TenantStore:
    """带 workspace_id 强隔离的元数据读写接口。"""

    def __init__(self, meta_db: MetaDatabase, tenant_root: str | Path | None = None) -> None:
        self.meta_db = meta_db
        if tenant_root is None:
            storage_root = os.environ.get("STORAGE_ROOT", str(_BASE_DIR / "storage"))
            self.tenant_root = Path(storage_root) / "workspaces"
        else:
            self.tenant_root = Path(tenant_root)

    # ── 审计日志 ────────────────────────────────────────

    def record_audit(
        self,
        ctx: TenantContext,
        action: str,
        payload: dict[str, Any] | None = None,
    ) -> None:
        with self.meta_db.session() as db:
            db.add(
                AuditLog(
                    user_id=ctx.user_id,
                    workspace_id=ctx.workspace_id,
                    action=action,
                    payload_json=json.dumps(payload, ensure_ascii=False) if payload is not None else None,
                )
            )

    # ── 数据集 ──────────────────────────────────────────

    def ensure_builtin_dataset(self, ctx: TenantContext) -> dict[str, Any]:
        """幂等确保当前工作空间存在内置只读数据集记录。"""
        with self.meta_db.session() as db:
            existing = db.scalar(
                select(Dataset)
                .where(
                    Dataset.workspace_id == ctx.workspace_id,
                    Dataset.schema_pack == "builtin",
                    Dataset.status == "ready",
                )
                .order_by(Dataset.created_at.asc())
            )
            if existing is not None:
                # 幂等标准化旧版 Phase 1/2 种子路径（data/ecommerce.db -> seeds/ecommerce.db）
                changed = False
                if existing.db_path and not os.path.exists(existing.db_path) and os.path.exists(config.ECOMMERCE_DB_PATH):
                    existing.db_path = config.ECOMMERCE_DB_PATH
                    changed = True
                if existing.artifacts_dir and not os.path.exists(existing.artifacts_dir) and os.path.exists(config.DEFAULT_ARTIFACTS_DIR):
                    existing.artifacts_dir = config.DEFAULT_ARTIFACTS_DIR
                    changed = True
                if changed:
                    db.flush()
                return {
                    "id": existing.id,
                    "workspace_id": existing.workspace_id,
                    "name": existing.name,
                    "db_path": existing.db_path,
                    "artifacts_dir": existing.artifacts_dir,
                    "schema_pack": existing.schema_pack,
                    "row_count": existing.row_count,
                    "status": existing.status,
                    "version_hash": existing.version_hash,
                }
            ds = Dataset(
                workspace_id=ctx.workspace_id,
                name=config.DEFAULT_DATASET_LABEL,
                db_path=config.ECOMMERCE_DB_PATH,
                artifacts_dir=config.DEFAULT_ARTIFACTS_DIR,
                schema_pack="builtin",
                row_count=3000,
                status="ready",
                version_hash="builtin_ecommerce_3k_v1",
            )
            db.add(ds)
            db.flush()
            return {
                "id": ds.id,
                "workspace_id": ds.workspace_id,
                "name": ds.name,
                "db_path": ds.db_path,
                "artifacts_dir": ds.artifacts_dir,
                "schema_pack": ds.schema_pack,
                "row_count": ds.row_count,
                "status": ds.status,
                "version_hash": ds.version_hash,
            }

    def register_dataset(
        self,
        ctx: TenantContext,
        *,
        name: str,
        db_path: str,
        artifacts_dir: str,
        schema_pack: str = "custom",
        row_count: int = 0,
        version_hash: str = "",
        status: str = "ready",
    ) -> dict[str, Any]:
        with self.meta_db.session() as db:
            ds = Dataset(
                workspace_id=ctx.workspace_id,
                name=name,
                db_path=db_path,
                artifacts_dir=artifacts_dir,
                schema_pack=schema_pack,
                row_count=row_count,
                version_hash=version_hash,
                status=status,
            )
            db.add(ds)
            db.flush()
            return {
                "id": ds.id,
                "workspace_id": ds.workspace_id,
                "name": ds.name,
                "db_path": ds.db_path,
                "artifacts_dir": ds.artifacts_dir,
                "schema_pack": ds.schema_pack,
                "row_count": ds.row_count,
                "status": ds.status,
                "version_hash": ds.version_hash,
            }

    def mark_dataset_failed(self, ctx: TenantContext, dataset_id: str, reason: str = "") -> None:
        with self.meta_db.session() as db:
            ds = db.get(Dataset, dataset_id)
            if ds is None or ds.workspace_id != ctx.workspace_id:
                raise PermissionError(f"数据集不存在或无权访问: {dataset_id}")
            ds.status = "failed"
            db.add(
                AuditLog(
                    user_id=ctx.user_id,
                    workspace_id=ctx.workspace_id,
                    action="dataset.failed",
                    payload_json=json.dumps({"dataset_id": dataset_id, "reason": reason}, ensure_ascii=False),
                )
            )

    def list_datasets(self, ctx: TenantContext) -> list[dict[str, Any]]:
        with self.meta_db.session() as db:
            rows = db.scalars(
                select(Dataset)
                .where(
                    Dataset.workspace_id == ctx.workspace_id,
                    Dataset.status == "ready",
                )
                .order_by(desc(Dataset.created_at))
            ).all()
            return [
                {
                    "id": r.id,
                    "name": r.name,
                    "schema_pack": r.schema_pack,
                    "row_count": r.row_count,
                    "status": r.status,
                    "version_hash": r.version_hash,
                }
                for r in rows
            ]

    def get_dataset(self, ctx: TenantContext, dataset_id: str) -> dict[str, Any]:
        with self.meta_db.session() as db:
            ds = db.get(Dataset, dataset_id)
            if ds is None or ds.workspace_id != ctx.workspace_id or ds.status != "ready":
                raise PermissionError(f"数据集不存在或无权访问: {dataset_id}")
            return {
                "id": ds.id,
                "workspace_id": ds.workspace_id,
                "name": ds.name,
                "db_path": ds.db_path,
                "artifacts_dir": ds.artifacts_dir,
                "schema_pack": ds.schema_pack,
                "row_count": ds.row_count,
                "status": ds.status,
                "version_hash": ds.version_hash,
            }

    # ── 会话与消息 ──────────────────────────────────────

    def create_conversation(
        self,
        ctx: TenantContext,
        *,
        title: str = "新对话",
        dataset_id: str | None = None,
        reuse_empty: bool = False,
        max_conversations: int | None = None,
    ) -> dict[str, Any]:
        did = dataset_id or ctx.dataset_id
        if did is not None:
            self.get_dataset(ctx, did)  # 强制校验归属
        cap = max_conversations if max_conversations is not None else int(getattr(config, "MAX_CONVERSATIONS_PER_USER", 50))
        with self.meta_db.session() as db:
            existing_convs = db.scalars(
                select(Conversation)
                .where(
                    Conversation.workspace_id == ctx.workspace_id,
                    Conversation.user_id == ctx.user_id,
                    Conversation.is_archived == False,  # noqa: E712
                )
                .order_by(desc(Conversation.updated_at))
            ).all()
            if reuse_empty:
                for c in existing_convs:
                    msg_cnt = db.scalar(select(Message.id).where(Message.conversation_id == c.id).limit(1))
                    if msg_cnt is None and (c.title or "新对话") == "新对话":
                        return {
                            "id": c.id,
                            "workspace_id": c.workspace_id,
                            "user_id": c.user_id,
                            "dataset_id": c.dataset_id,
                            "title": c.title,
                            "reused": True,
                        }
            if cap > 0 and len(existing_convs) >= cap:
                raise ValueError(f"已达会话上限（{cap} 个），请先删除或归档旧会话")
            conv = Conversation(
                workspace_id=ctx.workspace_id,
                user_id=ctx.user_id,
                dataset_id=did,
                title=(title or "新对话").strip()[:200] or "新对话",
            )
            db.add(conv)
            db.flush()
            return {
                "id": conv.id,
                "workspace_id": conv.workspace_id,
                "user_id": conv.user_id,
                "dataset_id": conv.dataset_id,
                "title": conv.title,
                "reused": False,
            }

    def list_conversations(self, ctx: TenantContext) -> list[dict[str, Any]]:
        with self.meta_db.session() as db:
            rows = db.scalars(
                select(Conversation)
                .where(
                    Conversation.workspace_id == ctx.workspace_id,
                    Conversation.user_id == ctx.user_id,
                    Conversation.is_archived == False,  # noqa: E712
                )
                .order_by(desc(Conversation.is_pinned), desc(Conversation.updated_at))
            ).all()
            return [
                {
                    "id": r.id,
                    "title": r.title,
                    "dataset_id": r.dataset_id,
                    "is_pinned": bool(r.is_pinned),
                    "updated_at": r.updated_at.strftime("%m-%d %H:%M") if r.updated_at else "",
                }
                for r in rows
            ]

    def rename_conversation(
        self,
        ctx: TenantContext,
        conversation_id: str,
        title: str,
    ) -> dict[str, Any]:
        clean = (title or "").strip()[:200]
        if not clean:
            raise ValueError("会话标题不能为空")
        with self.meta_db.session() as db:
            conv = db.get(Conversation, conversation_id)
            if conv is None or conv.workspace_id != ctx.workspace_id or conv.user_id != ctx.user_id:
                raise PermissionError(f"会话不存在或无权访问: {conversation_id}")
            conv.title = clean
            db.flush()
            return {"id": conv.id, "title": conv.title, "dataset_id": conv.dataset_id}

    def delete_conversation(self, ctx: TenantContext, conversation_id: str) -> None:
        with self.meta_db.session() as db:
            conv = db.get(Conversation, conversation_id)
            if conv is None or conv.workspace_id != ctx.workspace_id or conv.user_id != ctx.user_id:
                raise PermissionError(f"会话不存在或无权访问: {conversation_id}")
            db.delete(conv)

    def append_message(
        self,
        ctx: TenantContext,
        conversation_id: str,
        *,
        role: str,
        content: str,
        sql_used: str | None = None,
        tool_trace: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        with self.meta_db.session() as db:
            conv = db.get(Conversation, conversation_id)
            if conv is None or conv.workspace_id != ctx.workspace_id or conv.user_id != ctx.user_id:
                raise PermissionError(f"会话不存在或无权访问: {conversation_id}")
            msg = Message(
                conversation_id=conv.id,
                role=role,
                content=content,
                sql_used=sql_used,
                tool_trace_json=json.dumps(tool_trace, ensure_ascii=False) if tool_trace is not None else None,
            )
            db.add(msg)
            # 若会话仍是默认标题「新对话」且这是第一条用户消息，则自动用问题摘要命名
            if role == "user" and (conv.title or "").strip() in ("", "新对话"):
                auto_title = re.sub(r"\s+", " ", (content or "").strip())[:24]
                if auto_title:
                    conv.title = auto_title
            db.flush()
            return {"id": msg.id, "conversation_id": conv.id, "role": msg.role, "content": msg.content, "title": conv.title}

    def get_messages(self, ctx: TenantContext, conversation_id: str) -> list[dict[str, Any]]:
        with self.meta_db.session() as db:
            conv = db.get(Conversation, conversation_id)
            if conv is None or conv.workspace_id != ctx.workspace_id or conv.user_id != ctx.user_id:
                raise PermissionError(f"会话不存在或无权访问: {conversation_id}")
            rows = db.scalars(
                select(Message)
                .where(Message.conversation_id == conv.id)
                .order_by(Message.created_at.asc())
            ).all()
            return [
                {
                    "id": r.id,
                    "role": r.role,
                    "content": r.content,
                    "sql_used": r.sql_used,
                    "tool_trace": json.loads(r.tool_trace_json) if r.tool_trace_json else None,
                }
                for r in rows
            ]

    # ── 报告元数据与缓存 ────────────────────────────────

    def list_reports(self, ctx: TenantContext) -> list[dict[str, Any]]:
        with self.meta_db.session() as db:
            rows = db.scalars(
                select(ReportRecord)
                .where(
                    ReportRecord.workspace_id == ctx.workspace_id,
                    ReportRecord.status == "ready",
                )
                .order_by(desc(ReportRecord.created_at))
            ).all()
            return [
                {
                    "id": r.id,
                    "title": r.title or "分析报告",
                    "dataset_id": r.dataset_id,
                    "cache_key": r.cache_key,
                    "pdf_path": r.pdf_path,
                    "md_path": r.md_path,
                    "html_path": r.html_path,
                    "use_llm": r.use_llm,
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ]

    def find_cached_report(self, ctx: TenantContext, cache_key: str) -> dict[str, Any] | None:
        with self.meta_db.session() as db:
            row = db.scalar(
                select(ReportRecord)
                .where(
                    ReportRecord.workspace_id == ctx.workspace_id,
                    ReportRecord.cache_key == cache_key,
                    ReportRecord.status == "ready",
                )
                .order_by(desc(ReportRecord.created_at))
            )
            if row is None:
                return None
            # 缓存文件若被清理则视为未命中
            if row.pdf_path and not os.path.exists(row.pdf_path):
                return None
            return {
                "id": row.id,
                "dataset_id": row.dataset_id,
                "cache_key": row.cache_key,
                "pdf_path": row.pdf_path,
                "md_path": row.md_path,
                "html_path": row.html_path,
                "use_llm": row.use_llm,
                "created_at": row.created_at.isoformat() if row.created_at else "",
            }

    def save_report_record(
        self,
        ctx: TenantContext,
        *,
        dataset_id: str | None,
        sections: list[str],
        use_llm: bool,
        cache_key: str,
        title: str = "分析报告",
        pdf_path: str | None = None,
        md_path: str | None = None,
        html_path: str | None = None,
        status: str = "ready",
        retention_days: int = 30,
    ) -> dict[str, Any]:
        from datetime import datetime, timedelta, timezone
        sections_hash = hashlib.sha256(",".join(sorted(set(sections))).encode("utf-8")).hexdigest()
        expires_at = (
            datetime.now(timezone.utc) + timedelta(days=int(retention_days))
            if retention_days and int(retention_days) > 0
            else None
        )
        with self.meta_db.session() as db:
            rec = ReportRecord(
                workspace_id=ctx.workspace_id,
                user_id=ctx.user_id,
                dataset_id=dataset_id,
                title=(title or "分析报告").strip()[:200],
                sections_hash=sections_hash,
                use_llm=use_llm,
                status=status,
                pdf_path=pdf_path,
                md_path=md_path,
                html_path=html_path,
                cache_key=cache_key,
                expires_at=expires_at,
            )
            db.add(rec)
            db.flush()
            return {
                "id": rec.id,
                "dataset_id": rec.dataset_id,
                "title": rec.title,
                "cache_key": rec.cache_key,
                "status": rec.status,
                "created_at": rec.created_at.isoformat() if rec.created_at else "",
            }

    def update_conversation_summary(self, ctx: TenantContext, conversation_id: str, summary_text: str) -> None:
        with self.meta_db.session() as db:
            conv = db.get(Conversation, conversation_id)
            if conv is None or conv.workspace_id != ctx.workspace_id or conv.user_id != ctx.user_id:
                raise PermissionError(f"会话不存在或无权访问: {conversation_id}")
            conv.summary_text = (summary_text or "").strip()[:4000]

    def get_conversation_summary(self, ctx: TenantContext, conversation_id: str) -> str:
        with self.meta_db.session() as db:
            conv = db.get(Conversation, conversation_id)
            if conv is None or conv.workspace_id != ctx.workspace_id or conv.user_id != ctx.user_id:
                raise PermissionError(f"会话不存在或无权访问: {conversation_id}")
            return conv.summary_text or ""

    def cleanup_expired_reports(self, ctx: TenantContext, *, max_reports: int = 30) -> int:
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        removed_ids: list[str] = []
        with self.meta_db.session() as db:
            rows = db.scalars(
                select(ReportRecord)
                .where(ReportRecord.workspace_id == ctx.workspace_id)
                .order_by(desc(ReportRecord.created_at))
            ).all()
            for idx, r in enumerate(rows):
                exp_dt = None
                if r.expires_at is not None:
                    exp_dt = (
                        r.expires_at.astimezone(timezone.utc)
                        if r.expires_at.tzinfo is not None
                        else r.expires_at.replace(tzinfo=timezone.utc)
                    )
                expired = exp_dt is not None and exp_dt < now
                over_cap = max_reports > 0 and idx >= max_reports
                if expired or over_cap:
                    removed_ids.append(r.id)
                    db.delete(r)
        for rid in removed_ids:
            target_dir = ctx.report_dir(rid, root=self.tenant_root)
            if target_dir.exists():
                shutil.rmtree(target_dir, ignore_errors=True)
        return len(removed_ids)

    def mark_report_failed(self, ctx: TenantContext, report_id: str, reason: str = "") -> None:
        with self.meta_db.session() as db:
            rec = db.get(ReportRecord, report_id)
            if rec is None or rec.workspace_id != ctx.workspace_id:
                raise PermissionError(f"报告不存在或无权访问: {report_id}")
            rec.status = "failed"
            db.add(
                AuditLog(
                    user_id=ctx.user_id,
                    workspace_id=ctx.workspace_id,
                    action="report.failed",
                    payload_json=json.dumps({"report_id": report_id, "reason": reason}, ensure_ascii=False),
                )
            )

    def delete_report(self, ctx: TenantContext, report_id: str) -> None:
        with self.meta_db.session() as db:
            rec = db.get(ReportRecord, report_id)
            if rec is None or rec.workspace_id != ctx.workspace_id:
                raise PermissionError(f"报告不存在或无权访问: {report_id}")
            db.delete(rec)
        target_dir = ctx.report_dir(report_id, root=self.tenant_root)
        if target_dir.exists():
            shutil.rmtree(target_dir, ignore_errors=True)

    # ── 用量统计与审计查询（供用户中心展示） ──────────────

    def get_workspace_usage(self, ctx: TenantContext) -> dict[str, Any]:
        with self.meta_db.session() as db:
            ds_cnt = len(
                db.scalars(
                    select(Dataset.id).where(Dataset.workspace_id == ctx.workspace_id, Dataset.status == "ready")
                ).all()
            )
            conv_cnt = len(
                db.scalars(
                    select(Conversation.id).where(
                        Conversation.workspace_id == ctx.workspace_id,
                        Conversation.user_id == ctx.user_id,
                        Conversation.is_archived == False,  # noqa: E712
                    )
                ).all()
            )
            rep_cnt = len(
                db.scalars(
                    select(ReportRecord.id).where(
                        ReportRecord.workspace_id == ctx.workspace_id,
                        ReportRecord.status == "ready",
                    )
                ).all()
            )
        ws_dir = resolve_tenant_dir(self.tenant_root, ctx.workspace_id)
        size_bytes = 0
        if ws_dir.exists():
            for p in ws_dir.rglob("*"):
                if p.is_file():
                    try:
                        size_bytes += p.stat().st_size
                    except OSError:
                        pass
        return {
            "dataset_count": ds_cnt,
            "conversation_count": conv_cnt,
            "conversation_limit": int(getattr(config, "MAX_CONVERSATIONS_PER_USER", 50)),
            "report_count": rep_cnt,
            "storage_mb": round(size_bytes / (1024 * 1024), 2),
        }

    def list_my_audit_logs(self, ctx: TenantContext, limit: int = 30) -> list[dict[str, Any]]:
        with self.meta_db.session() as db:
            rows = db.scalars(
                select(AuditLog)
                .where(
                    AuditLog.user_id == ctx.user_id,
                    (AuditLog.workspace_id == ctx.workspace_id) | (AuditLog.workspace_id.is_(None)),
                )
                .order_by(desc(AuditLog.created_at))
                .limit(int(limit))
            ).all()
            return [
                {
                    "action": r.action,
                    "detail": r.payload_json or "",
                    "time": r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                }
                for r in rows
            ]

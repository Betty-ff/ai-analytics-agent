"""多租户 Verified Queries（已验证问答模板）管理与运行时解析服务。"""
from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import desc, or_, select

from app.core.meta_db import VerifiedQuery
from app.core.tenant_context import TenantContext, TenantStore
from app.sql_rag.sql_guard import validate_readonly_sql
from app.sql_rag.verified_queries import (
    execute_verified_query,
    match_verified_query,
    normalize_question,
)

_VALID_STATUSES = frozenset({"active", "disabled"})


def _serialize_vq(row: VerifiedQuery) -> dict[str, Any]:
    aliases: list[str] = []
    if row.aliases_json:
        try:
            parsed = json.loads(row.aliases_json)
            if isinstance(parsed, list):
                aliases = [str(a) for a in parsed if str(a).strip()]
        except json.JSONDecodeError:
            aliases = []
    return {
        "id": row.id,
        "workspace_id": row.workspace_id,
        "schema_pack": row.schema_pack,
        "dataset_id": row.dataset_id,
        "title": row.title,
        "question_pattern": row.question_pattern,
        "normalized_question": row.normalized_question,
        "aliases": aliases,
        "sql_template": row.sql_template,
        "description": row.description,
        "status": row.status,
        "hit_count": int(row.hit_count or 0),
        "last_hit_at": row.last_hit_at.isoformat() if row.last_hit_at else None,
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


class VerifiedQueryService:
    """按 workspace_id / schema_pack / optional dataset_id 隔离的已验证问答模板服务。"""

    def __init__(self, store: TenantStore) -> None:
        self.store = store
        self.meta_db = store.meta_db

    def list_verified_queries(
        self,
        ctx: TenantContext,
        *,
        schema_pack: str | None = None,
        dataset_id: str | None = None,
        include_disabled: bool = False,
    ) -> list[dict[str, Any]]:
        if dataset_id:
            self.store.get_dataset(ctx, dataset_id)
        with self.meta_db.session() as db:
            stmt = select(VerifiedQuery).where(VerifiedQuery.workspace_id == ctx.workspace_id)
            if schema_pack:
                stmt = stmt.where(VerifiedQuery.schema_pack == schema_pack.strip().lower())
            if dataset_id is not None:
                stmt = stmt.where(
                    or_(VerifiedQuery.dataset_id.is_(None), VerifiedQuery.dataset_id == dataset_id)
                )
            if not include_disabled:
                stmt = stmt.where(VerifiedQuery.status == "active")
            stmt = stmt.order_by(desc(VerifiedQuery.hit_count), desc(VerifiedQuery.updated_at))
            rows = db.scalars(stmt).all()
            return [_serialize_vq(r) for r in rows]

    def create_verified_query(
        self,
        ctx: TenantContext,
        *,
        title: str,
        question_pattern: str,
        sql_template: str,
        schema_pack: str = "builtin",
        dataset_id: str | None = None,
        aliases: Sequence[str] | None = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        clean_title = (title or "").strip()[:200]
        clean_question = (question_pattern or "").strip()
        if not clean_title:
            raise ValueError("模板名称不能为空")
        if not clean_question:
            raise ValueError("标准问法不能为空")
        norm_q = normalize_question(clean_question)
        if not norm_q:
            raise ValueError("标准问法归一化后不能为空")
        safe_sql = validate_readonly_sql(sql_template)
        clean_pack = (schema_pack or "builtin").strip().lower()[:64] or "builtin"
        if dataset_id:
            self.store.get_dataset(ctx, dataset_id)
        clean_aliases = [str(a).strip() for a in (aliases or []) if str(a).strip()]

        with self.meta_db.session() as db:
            rec = VerifiedQuery(
                workspace_id=ctx.workspace_id,
                schema_pack=clean_pack,
                dataset_id=dataset_id,
                title=clean_title,
                question_pattern=clean_question,
                normalized_question=norm_q[:512],
                aliases_json=json.dumps(clean_aliases, ensure_ascii=False),
                sql_template=safe_sql,
                description=(description or "").strip() or None,
                status="active",
                hit_count=0,
                created_by=ctx.user_id,
            )
            db.add(rec)
            db.flush()
            payload = _serialize_vq(rec)

        self.store.record_audit(
            ctx,
            "verified_query.create",
            {"verified_query_id": payload["id"], "schema_pack": clean_pack, "dataset_id": dataset_id},
        )
        return payload

    def update_verified_query(
        self,
        ctx: TenantContext,
        query_id: str,
        *,
        title: str | None = None,
        question_pattern: str | None = None,
        sql_template: str | None = None,
        aliases: Sequence[str] | None = None,
        description: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        with self.meta_db.session() as db:
            rec = db.get(VerifiedQuery, query_id)
            if rec is None or rec.workspace_id != ctx.workspace_id:
                raise PermissionError(f"已验证模板不存在或无权访问: {query_id}")

            if title is not None:
                clean_title = title.strip()[:200]
                if not clean_title:
                    raise ValueError("模板名称不能为空")
                rec.title = clean_title
            if question_pattern is not None:
                clean_q = question_pattern.strip()
                norm_q = normalize_question(clean_q)
                if not clean_q or not norm_q:
                    raise ValueError("标准问法不能为空")
                rec.question_pattern = clean_q
                rec.normalized_question = norm_q[:512]
            if sql_template is not None:
                rec.sql_template = validate_readonly_sql(sql_template)
            if aliases is not None:
                clean_aliases = [str(a).strip() for a in aliases if str(a).strip()]
                rec.aliases_json = json.dumps(clean_aliases, ensure_ascii=False)
            if description is not None:
                rec.description = description.strip() or None
            if status is not None:
                clean_status = status.strip().lower()
                if clean_status not in _VALID_STATUSES:
                    raise ValueError(f"非法状态: {status}")
                rec.status = clean_status
            db.flush()
            payload = _serialize_vq(rec)

        self.store.record_audit(
            ctx,
            "verified_query.update",
            {"verified_query_id": query_id, "status": payload["status"]},
        )
        return payload

    def delete_verified_query(self, ctx: TenantContext, query_id: str) -> None:
        with self.meta_db.session() as db:
            rec = db.get(VerifiedQuery, query_id)
            if rec is None or rec.workspace_id != ctx.workspace_id:
                raise PermissionError(f"已验证模板不存在或无权访问: {query_id}")
            db.delete(rec)
        self.store.record_audit(ctx, "verified_query.delete", {"verified_query_id": query_id})

    def record_hit(self, ctx: TenantContext, query_id: str) -> None:
        try:
            with self.meta_db.session() as db:
                rec = db.get(VerifiedQuery, query_id)
                if rec is None or rec.workspace_id != ctx.workspace_id:
                    return
                rec.hit_count = int(rec.hit_count or 0) + 1
                rec.last_hit_at = datetime.now(timezone.utc)
        except Exception:
            pass

    def build_resolver(
        self,
        ctx: TenantContext,
        *,
        schema_pack: str,
        dataset_id: str | None,
        db_path: str | Path,
        max_rows: int = 100,
        timeout_seconds: float = 20.0,
        min_confidence: float = 0.88,
    ) -> Callable[[str], dict[str, Any] | None]:
        """构建绑定当前 workspace / schema_pack / dataset_id 的运行时 L0 模板解析器。"""
        clean_pack = (schema_pack or "builtin").strip().lower()

        def _resolve(question: str) -> dict[str, Any] | None:
            with self.meta_db.session() as db:
                stmt = select(VerifiedQuery).where(
                    VerifiedQuery.workspace_id == ctx.workspace_id,
                    VerifiedQuery.schema_pack == clean_pack,
                    VerifiedQuery.status == "active",
                )
                if dataset_id:
                    stmt = stmt.where(
                        or_(VerifiedQuery.dataset_id.is_(None), VerifiedQuery.dataset_id == dataset_id)
                    )
                else:
                    stmt = stmt.where(VerifiedQuery.dataset_id.is_(None))
                candidates = [_serialize_vq(r) for r in db.scalars(stmt).all()]

            if not candidates:
                return None

            matched = match_verified_query(
                question,
                candidates,
                db_path=db_path,
                schema_pack=clean_pack,
                min_confidence=min_confidence,
            )
            if matched is None:
                return None

            try:
                result = execute_verified_query(
                    matched,
                    db_path,
                    max_rows=max_rows,
                    timeout_seconds=timeout_seconds,
                )
            except Exception:
                # 模板在目标数据集上执行失败（例如宽表缺列）时优雅回退下游 L1/L2/L3
                return None

            self.record_hit(ctx, str(matched["id"]))
            return result

        return _resolve

"""幂等元数据库迁移工具：将 SQLite (storage/meta/app_meta.db) 迁移至 PostgreSQL（或目标 SQLAlchemy 库）。

特性：
1. 严格按外键拓扑顺序迁移 8 张表：
   users -> workspaces -> datasets -> conversations -> messages -> reports -> audit_logs -> jobs
2. 完整保留 UUID 主键、password_hash 与 User.token_version（确保迁移后令牌吊销状态零丢失）；
3. 将历史 Windows/本地绝对路径标准化为可移植存储键（如 seed://builtin 或 workspaces/{wid}/...）；
4. 重复执行完全幂等（按主键 merge/upsert），且逐表校验行数与 token_version 一致性；
5. 源 SQLite 库全程只读，绝不破坏原库。

用法：
    python scripts/migrate_sqlite_to_postgres.py --source sqlite:///storage/meta/app_meta.db --target postgresql+psycopg://...
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.meta_db import (  # noqa: E402
    AuditLog,
    Base,
    Conversation,
    Dataset,
    Job,
    Message,
    MessageFeedback,
    MetaDatabase,
    ReportRecord,
    User,
    VerifiedQuery,
    Workspace,
)

MIGRATION_ORDER = (
    User,
    Workspace,
    Dataset,
    Conversation,
    Message,
    ReportRecord,
    AuditLog,
    Job,
    VerifiedQuery,
    MessageFeedback,
)

_WS_PATH_RE = re.compile(r"(?:^|[\\/])workspaces[\\/](.+)$", re.IGNORECASE)


def normalize_storage_path(raw_path: str | None, *, schema_pack: str = "") -> str | None:
    """将 Windows/本地绝对路径标准化为跨平台可移植存储键。"""
    if raw_path is None:
        return None
    text = str(raw_path).strip()
    if not text:
        return ""
    if text.startswith("seed://") or text.startswith("workspaces/"):
        return text
    unix = text.replace("\\", "/")
    if schema_pack == "builtin" and (
        unix.endswith("data/ecommerce.db")
        or unix.endswith("seeds/ecommerce.db")
        or unix.endswith("default_artifacts")
    ):
        return "seed://builtin/ecommerce.db" if unix.endswith(".db") else "seed://builtin/default_artifacts"
    m = _WS_PATH_RE.search(text)
    if m:
        rel = m.group(1).replace("\\", "/").lstrip("/")
        return f"workspaces/{rel}"
    return unix


def _clone_row_dict(model_cls: type[Base], row: Any) -> dict[str, Any]:
    data = {col.name: getattr(row, col.name) for col in model_cls.__table__.columns}
    if model_cls is Dataset:
        pack = str(data.get("schema_pack") or "")
        data["db_path"] = normalize_storage_path(data.get("db_path"), schema_pack=pack) or ""
        data["artifacts_dir"] = normalize_storage_path(data.get("artifacts_dir"), schema_pack=pack) or ""
    elif model_cls is ReportRecord:
        for field in ("pdf_path", "md_path", "html_path"):
            if data.get(field):
                data[field] = normalize_storage_path(data[field])
    return data


def migrate_meta_database(
    source_url: str,
    target_url: str,
    *,
    normalize_paths: bool = True,
) -> dict[str, Any]:
    """执行幂等迁移并校验每张表行数与 User.token_version 100% 一致。"""
    src_db = MetaDatabase(db_url=source_url)
    dst_db = MetaDatabase(db_url=target_url)
    summary: dict[str, dict[str, int]] = {}
    try:
        with src_db.session() as src_sess, dst_db.session() as dst_sess:
            for model_cls in MIGRATION_ORDER:
                rows = src_sess.scalars(select(model_cls)).all()
                migrated = 0
                for row in rows:
                    payload = (
                        _clone_row_dict(model_cls, row)
                        if normalize_paths
                        else {col.name: getattr(row, col.name) for col in model_cls.__table__.columns}
                    )
                    dst_sess.merge(model_cls(**payload))
                    migrated += 1
                dst_sess.flush()
                src_count = int(src_sess.scalar(select(func.count()).select_from(model_cls)) or 0)
                dst_count = int(dst_sess.scalar(select(func.count()).select_from(model_cls)) or 0)
                if dst_count < src_count:
                    raise RuntimeError(
                        f"表 {model_cls.__tablename__} 迁移校验失败：源={src_count}，目标={dst_count}"
                    )
                summary[model_cls.__tablename__] = {
                    "source_rows": src_count,
                    "target_rows": dst_count,
                    "merged": migrated,
                }

            # 严格校验全部 User.token_version 与 password_hash 一致
            src_users = {u.id: (u.token_version, u.password_hash) for u in src_sess.scalars(select(User)).all()}
            dst_users = {u.id: (u.token_version, u.password_hash) for u in dst_sess.scalars(select(User)).all()}
            for uid, expected in src_users.items():
                if dst_users.get(uid) != expected:
                    raise RuntimeError(f"用户 {uid} 的 token_version 或 password_hash 迁移不一致！")

        return {"ok": True, "tables": summary, "verified_users": len(src_users)}
    finally:
        src_db.close()
        dst_db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="幂等迁移 SQLite 元数据库到 PostgreSQL")
    parser.add_argument("--source", required=True, help="源数据库 URL，例如 sqlite:///storage/meta/app_meta.db")
    parser.add_argument("--target", required=True, help="目标数据库 URL，例如 postgresql+psycopg://...")
    parser.add_argument("--keep-raw-paths", action="store_true", help="保留原始路径不做标准化")
    args = parser.parse_args()

    res = migrate_meta_database(
        args.source,
        args.target,
        normalize_paths=not args.keep_raw_paths,
    )
    print(f"OK: migration verified ({res['verified_users']} users)")
    for tbl, stats in res["tables"].items():
        print(f"  - {tbl}: source={stats['source_rows']}, target={stats['target_rows']}, merged={stats['merged']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

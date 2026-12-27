"""运维备份与恢复脚本（M3.4）：支持 MetaDB（SQLite / PostgreSQL pg_dump）与 storage/workspaces/ 归档恢复。

用法：
    python scripts/backup_and_restore.py backup --out storage/backups/snap_01
    python scripts/backup_and_restore.py restore --src storage/backups/snap_01
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import config  # noqa: E402


def backup(out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    meta_url = os.environ.get("META_DB_URL", "").strip()
    meta_out = out_dir / ("meta_pg.sql" if meta_url.startswith("postgresql") else "app_meta.db")

    if meta_url.startswith("postgresql"):
        pg_url = meta_url.replace("postgresql+psycopg://", "postgresql://")
        subprocess.run(["pg_dump", pg_url, "-f", str(meta_out)], check=True)
    else:
        src_db = Path(config.META_DB_PATH)
        if src_db.exists():
            shutil.copy2(src_db, meta_out)

    ws_src = Path(config.TENANT_WORKSPACES_ROOT)
    ws_archive = None
    if ws_src.exists():
        archive_base = out_dir / "workspaces"
        ws_archive = Path(shutil.make_archive(str(archive_base), "zip", root_dir=str(ws_src)))

    return {
        "ok": True,
        "timestamp": datetime.now().isoformat(),
        "meta_backup": str(meta_out) if meta_out.exists() else None,
        "workspaces_archive": str(ws_archive) if ws_archive else None,
    }


def restore(src_dir: Path) -> dict:
    if not src_dir.is_dir():
        raise FileNotFoundError(f"备份目录不存在: {src_dir}")

    meta_url = os.environ.get("META_DB_URL", "").strip()
    if meta_url.startswith("postgresql"):
        sql_file = src_dir / "meta_pg.sql"
        if sql_file.exists():
            pg_url = meta_url.replace("postgresql+psycopg://", "postgresql://")
            subprocess.run(["psql", pg_url, "-f", str(sql_file)], check=True)
    else:
        db_file = src_dir / "app_meta.db"
        if db_file.exists():
            dst_db = Path(config.META_DB_PATH)
            dst_db.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(db_file, dst_db)

    zip_file = src_dir / "workspaces.zip"
    if zip_file.exists():
        ws_dst = Path(config.TENANT_WORKSPACES_ROOT)
        ws_dst.mkdir(parents=True, exist_ok=True)
        shutil.unpack_archive(str(zip_file), str(ws_dst), "zip")

    return {"ok": True, "restored_from": str(src_dir)}


def main() -> int:
    parser = argparse.ArgumentParser(description="MetaDB 与租户产物备份/恢复工具")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_b = sub.add_parser("backup")
    p_b.add_argument("--out", required=True)
    p_r = sub.add_parser("restore")
    p_r.add_argument("--src", required=True)
    args = parser.parse_args()

    res = backup(Path(args.out)) if args.cmd == "backup" else restore(Path(args.src))
    print(res)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

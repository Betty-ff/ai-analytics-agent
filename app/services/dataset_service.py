"""数据集上传、编码探测、字段映射校验与多租户沙箱管道服务。"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
from pathlib import Path
from typing import Any, Callable

import pandas as pd

from app import config
from app.analytics.auto_pipeline import (
    detect_columns,
    detect_columns_with_confidence,
    pipeline_summary,
    run_full_pipeline,
)
from app.core.artifact_store import ArtifactStore
from app.core.tenant_context import TenantContext, TenantStore

REQUIRED_ROLES = ("order_date", "total_amount")
ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "gbk", "latin1")


def detect_csv_encoding(file_path: str | Path) -> str:
    path = Path(file_path)
    raw = path.read_bytes()[:65536]
    for enc in ENCODINGS:
        try:
            raw.decode(enc)
            return enc
        except UnicodeDecodeError:
            continue
    return "utf-8"


def preview_csv_columns(file_path: str | Path, *, nrows: int = 200) -> dict[str, Any]:
    """读取 CSV 样本，返回编码、行数估计、质量统计与自动字段映射建议。"""
    with open(file_path, "rb") as fb:
        head_bytes = fb.read(8192)
    if b"\x00" in head_bytes:
        raise ValueError("文件包含二进制控制字符，不是有效的 CSV 文本文件")
    enc = detect_csv_encoding(file_path)
    df = pd.read_csv(file_path, encoding=enc, nrows=nrows)
    with open(file_path, "r", encoding=enc, errors="ignore") as f:
        total_rows = max(0, sum(1 for _ in f) - 1)
    confidence = detect_columns_with_confidence(df)
    mapping = confidence.get("mapping") or detect_columns(df)
    null_ratio = float(df.isna().mean().mean()) if len(df) > 0 and len(df.columns) > 0 else 0.0
    return {
        "encoding": enc,
        "total_rows": total_rows,
        "columns": list(df.columns),
        "column_count": len(df.columns),
        "null_ratio": round(null_ratio, 4),
        "mapping": mapping,
        "confidence": confidence.get("confidence", {}),
        "missing_required": [r for r in REQUIRED_ROLES if r not in mapping],
        "sample_rows": df.head(5).fillna("").to_dict(orient="records"),
    }


def validate_column_overrides(
    overrides: dict[str, str] | None,
    columns: list[str],
) -> tuple[dict[str, str], list[str]]:
    clean: dict[str, str] = {}
    errors: list[str] = []
    col_set = set(columns)
    for role, col in (overrides or {}).items():
        r = str(role or "").strip()
        c = str(col or "").strip()
        if not r or not c:
            continue
        if c not in col_set:
            errors.append(f"列 '{c}' 不存在于上传 CSV 中")
            continue
        clean[r] = c
    return clean, errors


class DatasetService:
    """多租户数据集管理与 ETL 执行服务。"""

    def __init__(
        self,
        store: TenantStore,
        artifact_store: ArtifactStore | None = None,
    ) -> None:
        self.store = store
        self.artifact_store = artifact_store

    def list_datasets(self, ctx: TenantContext) -> list[dict[str, Any]]:
        self.store.ensure_builtin_dataset(ctx)
        return self.store.list_datasets(ctx)

    def get_dataset(self, ctx: TenantContext, dataset_id: str | None = None) -> dict[str, Any]:
        if not dataset_id:
            return self.store.ensure_builtin_dataset(ctx)
        return self.store.get_dataset(ctx, dataset_id)

    def ensure_builtin(self, ctx: TenantContext) -> dict[str, Any]:
        return self.store.ensure_builtin_dataset(ctx)

    def run_upload_pipeline(
        self,
        ctx: TenantContext,
        *,
        csv_path: str | Path,
        original_filename: str,
        column_overrides: dict[str, str] | None = None,
        time_budget: int | None = None,
        progress_callback: Callable[[float, str], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        """在租户独立沙箱目录执行 CSV 清洗、RFM、AutoML 与宽表 SQLite 构建。"""
        src_path = Path(csv_path)
        dataset_id = uuid.uuid4().hex
        out_dir = ctx.dataset_dir(dataset_id, root=self.store.tenant_root)
        out_dir.mkdir(parents=True, exist_ok=True)
        overrides = dict(column_overrides or {})

        def _check_cancel() -> None:
            if cancel_check and cancel_check():
                raise RuntimeError("任务已被用户取消")

        try:
            _check_cancel()
            if progress_callback:
                progress_callback(0.1, "校验文件指纹与列名映射")
            preview = preview_csv_columns(src_path, nrows=200)
            if int(preview.get("total_rows", 0)) <= 0:
                raise ValueError("上传的 CSV 不包含有效数据行（0 行）")
            clean_overrides, override_errors = validate_column_overrides(
                overrides, preview.get("columns") or []
            )
            if override_errors:
                raise ValueError("; ".join(override_errors))
            effective_mapping: dict[str, str] = {
                k: str(v) for k, v in (preview.get("mapping") or {}).items() if v
            }
            for role, val in overrides.items():
                r_key = str(role or "").strip()
                if r_key and not str(val or "").strip():
                    effective_mapping.pop(r_key, None)
            effective_mapping.update(clean_overrides)
            missing_roles = [r for r in REQUIRED_ROLES if not effective_mapping.get(r)]
            if missing_roles:
                raise ValueError(
                    f"缺少必填字段映射：{', '.join(missing_roles)}，请先在映射表中指定对应列"
                )
            overrides = clean_overrides
            raw_bytes = src_path.read_bytes()
            vh = hashlib.sha256(
                raw_bytes + json.dumps(overrides, sort_keys=True, ensure_ascii=False).encode("utf-8")
            ).hexdigest()

            _check_cancel()
            if progress_callback:
                progress_callback(0.25, "运行预处理、RFM 分群与 AutoML 训练")

            logs: list[str] = []

            def _pipe_cb(msg: str) -> None:
                logs.append(msg)
                _check_cancel()
                if progress_callback:
                    if "RFM" in msg:
                        progress_callback(0.5, msg)
                    elif "AutoML" in msg:
                        progress_callback(0.7, msg)
                    elif "宽表" in msg or "完成" in msg:
                        progress_callback(0.9, msg)

            results = run_full_pipeline(
                str(src_path),
                output_dir=str(out_dir),
                time_budget=int(time_budget if time_budget is not None else config.AUTOML_TIME_BUDGET),
                column_overrides=overrides,
                activate_wide=False,
                progress_callback=_pipe_cb,
            )
            _check_cancel()

            db_file = out_dir / "current_wide.db"
            # 若启用对象存储，同步上传租户产物
            if self.artifact_store is not None and not hasattr(self.artifact_store, "root"):
                for item in out_dir.rglob("*"):
                    if item.is_file():
                        rel = item.relative_to(out_dir).as_posix()
                        key = f"{ctx.workspace_id}/datasets/{dataset_id}/{rel}"
                        self.artifact_store.put_file(key, item)

            ds_rec = self.store.register_dataset(
                ctx,
                name=os.path.basename(original_filename) or "uploaded.csv",
                db_path=str(db_file),
                artifacts_dir=str(out_dir),
                schema_pack="custom",
                row_count=int(
                    results.get("wide_rows")
                    or results.get("total_rows")
                    or results.get("preprocessing", {}).get("rows", 0)
                ),
                version_hash=vh,
            )
            self.store.record_audit(
                ctx,
                "dataset.upload",
                {"dataset_id": ds_rec["id"], "name": ds_rec["name"], "rows": ds_rec["row_count"]},
            )
            if progress_callback:
                progress_callback(1.0, "数据集处理完成")
            return {
                "dataset": ds_rec,
                "summary": pipeline_summary(results),
                "logs": logs,
            }
        except Exception:
            if out_dir.exists():
                shutil.rmtree(out_dir, ignore_errors=True)
            raise

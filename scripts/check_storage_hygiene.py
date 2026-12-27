"""检查运行态存储洁净度与 Step 2 目录分区边界门禁。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def check_hygiene(root: Path = ROOT) -> list[str]:
    issues: list[str] = []

    # 1. 根目录不应残留 report_* 或 automl_*.log
    for p in root.iterdir():
        if p.is_dir() and p.name.startswith("report_"):
            issues.append(f"根目录残留报告目录: {p.name}")
        if p.is_file() and p.name.startswith("automl_") and p.name.endswith(".log"):
            issues.append(f"根目录残留 AutoML 日志: {p.name}")

    # 2. analytics/dynamic_data（旧位置及新位置）不应包含文件
    for rel in (("analytics", "dynamic_data"), ("app", "analytics", "dynamic_data")):
        old_analytics_dyn = root.joinpath(*rel)
        if old_analytics_dyn.exists():
            files = [f for f in old_analytics_dyn.rglob("*") if f.is_file()]
            if files:
                issues.append(f"旧目录 {'/'.join(rel)} 含 {len(files)} 个文件")

    # 3. 根目录 dynamic_data 不应含运行产物
    legacy_dyn = root / "dynamic_data"
    if legacy_dyn.exists():
        non_keep = [f.name for f in legacy_dyn.iterdir() if f.name != ".gitkeep"]
        if non_keep:
            issues.append(f"旧目录 dynamic_data 仍含运行产物（应收敛至 storage/dynamic）: {', '.join(sorted(non_keep))}")

    # 4. Step 2 迁移门禁：禁止根 config.py 垫片、禁止 baseline_data/、禁止根 knowledge/ 重复文件
    if (root / "config.py").exists():
        issues.append("根目录仍存在 config.py（应仅保留 app/config.py，严禁双模块分裂）")
    if (root / "baseline_data").exists():
        issues.append("旧目录 baseline_data/ 尚未退役删除")

    kb_root = root / "knowledge"
    if kb_root.exists():
        dup_files = [f.name for f in kb_root.iterdir() if f.is_file()]
        if dup_files:
            issues.append(f"根目录 knowledge/ 仍存在重复文件（应仅保留 builtin/ 与 olist/）: {', '.join(sorted(dup_files))}")

    # 5. knowledge/builtin 与 seeds/ 分区完整性
    builtin = root / "knowledge" / "builtin"
    if not builtin.is_dir() or not (builtin / "metrics.json").exists():
        issues.append("knowledge/builtin/ 分区不完整或缺少 metrics.json")

    seeds_db = root / "seeds" / "ecommerce.db"
    seeds_art = root / "seeds" / "default_artifacts" / "预处理结果.csv"
    if not seeds_db.exists():
        issues.append("seeds/ecommerce.db 缺失")
    if not seeds_art.exists():
        issues.append("seeds/default_artifacts/预处理结果.csv 缺失")

    return issues


def main() -> int:
    issues = check_hygiene()
    if not issues:
        print("OK: storage hygiene and M3.1 Step 2 layout check passed.")
        return 0
    for item in issues:
        print(f"ISSUE: {item}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

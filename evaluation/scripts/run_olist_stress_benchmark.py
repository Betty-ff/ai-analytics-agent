"""Olist 9 表多租户并发压测脚本（非红线 Staging 基准工具，严禁触碰留出评测目录）。

用法：
    python evaluation/scripts/run_olist_stress_benchmark.py --db storage/benchmarks/olist/olist_9tables.db --concurrency 4
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import config  # noqa: E402
from app.analytics.overview_metrics import OverviewQueryFilter, query_overview_olap, query_overview_scenes  # noqa: E402
from app.sql_rag.metrics import execute_metric  # noqa: E402
from app.sql_rag.sql_semantic_verifier import verify_sql_semantics  # noqa: E402


def run_benchmark(db_path: Path, concurrency: int = 4, iterations: int = 2) -> dict:
    if not db_path.exists():
        raise FileNotFoundError(f"未找到 Olist 9 表数据库: {db_path}（请先运行 scripts/prepare_olist_benchmark.py）")

    metrics_path = Path(config.resolve_knowledge_file("metrics.json", "olist"))
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))

    # 1. 验证高危 3 表扇出拦截
    bad_sql = (
        "SELECT SUM(oi.price), SUM(op.payment_value) "
        "FROM olist_orders_dataset o "
        "JOIN olist_order_items_dataset oi ON oi.order_id = o.order_id "
        "JOIN olist_order_payments_dataset op ON op.order_id = o.order_id"
    )
    warnings = verify_sql_semantics(bad_sql, schema_pack="olist")
    fanout_blocked = any(w["code"] == "JOIN_FANOUT_SUM" and w["severity"] == "high" for w in warnings)

    # 2. 并发执行 Olist 受控指标 + OLAP 5 场景查询
    latencies_ms: list[float] = []
    errors: list[str] = []

    def _one_round(idx: int) -> None:
        t0 = time.perf_counter()
        try:
            for m in metrics[:4]:
                execute_metric(m, str(db_path))
            query_overview_olap(
                db_path=db_path,
                metrics_path=metrics_path,
                artifacts_dir=db_path.parent,
                schema_pack="olist",
                version_hash=f"bench_{idx}",
                filters=OverviewQueryFilter(time_grain="month"),
            )
            query_overview_scenes(
                db_path=db_path,
                artifacts_dir=db_path.parent,
                schema_pack="olist",
            )
            latencies_ms.append((time.perf_counter() - t0) * 1000)
        except Exception as exc:
            errors.append(str(exc))

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        futs = [pool.submit(_one_round, i) for i in range(concurrency * iterations)]
        for fut in futs:
            fut.result()

    p95 = sorted(latencies_ms)[int(len(latencies_ms) * 0.95) - 1] if latencies_ms else 0.0
    return {
        "db_path": str(db_path),
        "concurrency": concurrency,
        "runs": len(latencies_ms),
        "errors": errors,
        "fanout_interception_ok": fanout_blocked,
        "latency_ms": {
            "mean": round(statistics.mean(latencies_ms), 2) if latencies_ms else 0.0,
            "p95": round(p95, 2),
            "max": round(max(latencies_ms), 2) if latencies_ms else 0.0,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Olist 9 表并发基准压测")
    parser.add_argument("--db", default="storage/benchmarks/olist/olist_9tables.db")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--iterations", type=int, default=2)
    args = parser.parse_args()
    report = run_benchmark(ROOT / args.db, concurrency=args.concurrency, iterations=args.iterations)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if (not report["errors"] and report["fanout_interception_ok"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""上传态（宽表）20 题端到端评测：10 受控指标 + 10 自由 SQL。

数据源：``test_data/olist_ecommerce_merged.csv``（35k 行）经 standardize 落成
``dynamic_data/current_wide.db``，切到宽表数据源后跑题，跑完还原内置数据源。

用法：
    python evaluation/scripts/run_wide_suite.py
    python evaluation/scripts/run_wide_suite.py --model deepseek-v4-pro
    python evaluation/scripts/run_wide_suite.py --source test_data/olist_ecommerce_merged.csv
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DYN = Path(config.DYNAMIC_DATA_DIR)
WIDE_DB = DYN / "current_wide.db"
WIDE_METRICS = ROOT / "knowledge" / "builtin" / "wide_metrics.json"
DEFAULT_SOURCE = ROOT / "test_data" / "olist_ecommerce_merged.csv"


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="上传态宽表 20 题评测")
    p.add_argument("--source", default=str(DEFAULT_SOURCE), help="上传的 CSV 数据源")
    p.add_argument("--model", default=None, help="覆盖 OPENAI_MODEL")
    p.add_argument("--only", default="metric,free", help="metric,free 逗号分隔")
    p.add_argument("--output", default=None, help="输出目录")
    return p.parse_args()


def _retry(fn, *, attempts: int, tag: str):
    last_exc: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return fn(), attempt
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt < attempts:
                print(f"    [retry {tag} {attempt}/{attempts}] {exc}", flush=True)
                time.sleep(1.5)
    raise last_exc  # type: ignore[misc]


def sql_rows(db: str, sql: str) -> list[list]:
    conn = sqlite3.connect(db)
    try:
        return [list(r) for r in conn.execute(sql).fetchall()]
    finally:
        conn.close()


# 10 道自由 SQL 题（期望走 text_to_sql），ground truth 用宽表 sales 语义计算。
# sales 每行 = 一条订单明细（order_id × product_id），total_amount 是行级金额。
FREE_QUESTIONS = [
    ("f01_2017_orders", "2017年的订单数是多少？",
     "SELECT COUNT(DISTINCT order_id) FROM sales WHERE order_date LIKE '2017-%'"),
    ("f02_2017_gmv", "2017年的GMV是多少？",
     "SELECT ROUND(SUM(total_amount), 2) FROM sales WHERE order_date LIKE '2017-%'"),
    ("f03_top_category", "销售额最高的品类是哪一个？",
     "SELECT category FROM sales GROUP BY category ORDER BY SUM(total_amount) DESC LIMIT 1"),
    ("f04_top_region", "销售额最高的地区是哪一个？",
     "SELECT region FROM sales GROUP BY region ORDER BY SUM(total_amount) DESC LIMIT 1"),
    ("f05_2018_return_rate", "2018年的退货率是多少？",
     "SELECT ROUND(SUM(returned) * 100.0 / COUNT(*), 2) FROM sales WHERE order_date LIKE '2018-%'"),
    ("f06_top_region_aov", "客单价最高的地区是哪一个？",
     "SELECT region FROM sales GROUP BY region ORDER BY SUM(total_amount) / COUNT(DISTINCT order_id) DESC LIMIT 1"),
    ("f07_top_category_return", "哪个品类的退货率最高？",
     "SELECT category FROM sales GROUP BY category ORDER BY SUM(returned) * 100.0 / COUNT(*) DESC LIMIT 1"),
    ("f08_2017_monthly_orders", "2017年每个月的订单数分别是多少？",
     "SELECT substr(order_date, 1, 7) AS month, COUNT(DISTINCT order_id) AS cnt "
     "FROM sales WHERE order_date LIKE '2017-%' GROUP BY month ORDER BY month"),
    ("f09_2017_region_sales", "2017年各地区的销售额分别是多少？",
     "SELECT region, ROUND(SUM(total_amount), 2) AS sales FROM sales "
     "WHERE order_date LIKE '2017-%' GROUP BY region ORDER BY 2 DESC"),
    ("f10_orders_over_500", "销售额超过500元的订单有多少笔？",
     "SELECT COUNT(*) FROM (SELECT order_id FROM sales GROUP BY order_id "
     "HAVING SUM(total_amount) > 500)"),
]


def main() -> int:
    args = parse_args()
    if args.model:
        os.environ["OPENAI_MODEL"] = args.model
        os.environ.setdefault("LLM_PROVIDER", "openai")

    import pandas as pd  # noqa: E402
    from app import config  # noqa: E402
    from app.core import tools  # noqa: E402
    from app.sql_rag.data_standardizer import build_wide_db  # noqa: E402
    from app.sql_rag.evaluation import rows_match  # noqa: E402
    from app.sql_rag.metric_router import run_metric_question_with_router  # noqa: E402
    from app.sql_rag.ollama_model import create_ollama_model_callable  # noqa: E402

    only = {s.strip() for s in args.only.split(",") if s.strip()}
    src = Path(args.source)
    if not src.is_file():
        print(f"数据源不存在：{src}", file=sys.stderr)
        return 2

    # 1) 标准化并落成宽表
    df = pd.read_csv(src)
    print(f"数据源 {src.name}：{len(df)} 行 × {len(df.columns)} 列", flush=True)
    std_rows = build_wide_db(df, WIDE_DB)
    print(f"标准化完成 → {WIDE_DB}", flush=True)

    # 2) 切到宽表数据源（与生产上传后状态一致）
    config.set_wide_data_source(str(WIDE_DB), str(WIDE_METRICS))
    tools.reload_from_dir(str(DYN))

    metrics = json.loads(WIDE_METRICS.read_text(encoding="utf-8"))
    model_callable = create_ollama_model_callable(temperature=0.0, num_predict=64)

    results: list[dict] = []

    # ── 受控指标 10 题 ──────────────────────────────
    if "metric" in only:
        print(f"\n==== 受控指标（{len(metrics)} 题）====", flush=True)
        for i, m in enumerate(metrics, 1):
            q = _metric_question(m)
            t0 = time.perf_counter()
            try:
                def run_once():
                    return run_metric_question_with_router(
                        q, metrics, str(WIDE_DB), model_callable,
                        max_rows=100, timeout_seconds=30.0,
                    )

                mr, attempts = _retry(run_once, attempts=2, tag=m["id"])
                expected = sql_rows(str(WIDE_DB), m["sql"])
                ok = mr.get("status") == "ok"
                passed = ok and rows_match(mr.get("rows", []), expected)
                error = None
            except Exception as exc:  # noqa: BLE001
                mr = {"status": "error", "rows": None, "reason": str(exc)}
                ok = passed = False
                error = str(exc)
                attempts = 2
                expected = []
            elapsed = time.perf_counter() - t0
            results.append({
                "id": m["id"], "type": "metric", "question": q,
                "passed": passed, "status": mr.get("status"),
                "metric_id": mr.get("metric_id"),
                "route_source": mr.get("route_source"),
                "rows": mr.get("rows"), "expected": expected,
                "error": error, "attempts": attempts,
                "elapsed_s": round(elapsed, 2),
            })
            print(f"[{i}/{len(metrics)}] {m['id']}: {'PASS' if passed else 'FAIL'} "
                  f"(routed={mr.get('metric_id')}, {elapsed:.1f}s)", flush=True)

    # ── 自由 SQL 10 题 ──────────────────────────────
    if "free" in only:
        print(f"\n==== 自由 SQL（{len(FREE_QUESTIONS)} 题）====", flush=True)
        for i, (cid, question, gt_sql) in enumerate(FREE_QUESTIONS, 1):
            t0 = time.perf_counter()
            try:
                def run_once():
                    return tools.query_ecommerce_database.invoke({"question": question})

                raw, attempts = _retry(run_once, attempts=2, tag=cid)
                try:
                    payload = json.loads(str(raw))
                except json.JSONDecodeError:
                    payload = {"raw": str(raw)}
                source = payload.get("source")
                status = payload.get("status")
                rows = payload.get("rows")
                sql = payload.get("sql")
                expected = sql_rows(str(WIDE_DB), gt_sql)
                passed = status == "ok" and rows_match(rows or [], expected)
                error = payload.get("reason") or payload.get("error")
            except Exception as exc:  # noqa: BLE001
                payload = {}
                source = status = None
                rows = None
                sql = None
                expected = sql_rows(str(WIDE_DB), gt_sql)
                passed = False
                error = str(exc)
                attempts = 2
            elapsed = time.perf_counter() - t0
            results.append({
                "id": cid, "type": "free", "question": question,
                "passed": passed, "status": status, "source": source,
                "rows": rows, "expected": expected, "sql": sql,
                "error": error, "attempts": attempts,
                "elapsed_s": round(elapsed, 2),
            })
            print(f"[{i}/{len(FREE_QUESTIONS)}] {cid}: {'PASS' if passed else 'FAIL'} "
                  f"(source={source}, status={status}, {elapsed:.1f}s)", flush=True)

    # ── 还原内置数据源 ──────────────────────────────
    config.reset_builtin_data_source()
    tools.reload_from_dir(str(DYN), reset=True)

    # ── 汇总 ─────────────────────────────────────────
    metric_r = [r for r in results if r["type"] == "metric"]
    free_r = [r for r in results if r["type"] == "free"]
    metric_pass = sum(1 for r in metric_r if r["passed"])
    free_pass = sum(1 for r in free_r if r["passed"])
    total_pass = metric_pass + free_pass
    total = len(results)

    run_at = datetime.now().astimezone().isoformat(timespec="seconds")
    out_dir = Path(args.output) if args.output else (
        ROOT / "evaluation" / "runs" / f"wide_suite_{datetime.now():%Y%m%d_%H%M%S}"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    output = {
        "run_at": run_at,
        "model": f"{config.LLM_PROVIDER}:{config.LLM_MODEL}",
        "source": str(src),
        "source_rows": len(df),
        "wide_db": str(WIDE_DB),
        "summary": {
            "total": total, "passed": total_pass,
            "pass_rate": round(total_pass / total, 4) if total else 0.0,
            "metric": {"total": len(metric_r), "passed": metric_pass,
                       "pass_rate": round(metric_pass / len(metric_r), 4) if metric_r else 0.0},
            "free": {"total": len(free_r), "passed": free_pass,
                     "pass_rate": round(free_pass / len(free_r), 4) if free_r else 0.0},
        },
        "results": results,
    }
    (out_dir / "results.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print("\n" + "=" * 60)
    print("上传态宽表 20 题评测结果")
    print("=" * 60)
    print(f"模型：{config.LLM_PROVIDER}:{config.LLM_MODEL}")
    print(f"数据源：{src.name}（{len(df)} 行）")
    print(f"受控指标：{metric_pass}/{len(metric_r)} = "
          f"{output['summary']['metric']['pass_rate']:.1%}")
    print(f"自由 SQL：{free_pass}/{len(free_r)} = "
          f"{output['summary']['free']['pass_rate']:.1%}")
    print(f"合计：    {total_pass}/{total} = {output['summary']['pass_rate']:.1%}")
    print(f"\n结果已保存：{out_dir}")
    return 0 if total_pass == total else 1


def _metric_question(m: dict) -> str:
    """每个指标生成一句自然的问法（覆盖关键词路由）。"""
    name = m.get("name", "")
    kws = m.get("keywords", [])
    return {
        "wide_gmv": "GMV 总额是多少？",
        "wide_orders": "一共有多少笔订单？",
        "wide_aov": "客单价是多少？",
        "wide_units": "一共卖了多少件商品？",
        "wide_return_rate": "退货率是多少？",
        "wide_customer_count": "一共有多少位客户？",
        "wide_product_count": "一共有多少种商品？",
        "wide_category_sales": "各品类的销售分布怎么样？",
        "wide_region_sales": "各地区的销售分布怎么样？",
        "wide_monthly_gmv": "月度销售趋势怎么样？",
    }.get(m["id"], f"{name}是多少？")


if __name__ == "__main__":
    raise SystemExit(main())

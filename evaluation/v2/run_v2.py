"""Run the v2 180-case evaluation set.

Examples:
    python evaluation/v2/run_v2.py --split dev
    python evaluation/v2/run_v2.py --split dev,val
    python evaluation/v2/run_v2.py --split holdout --workers 4
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from evaluation.scripts.run_rag_eval import run_retrieval_evaluation  # noqa: E402
from sql_rag.evaluation import rows_match  # noqa: E402
from sql_rag.metric_router import run_metric_question_with_router  # noqa: E402
from sql_rag.metrics import execute_metric  # noqa: E402
from sql_rag.ollama_model import create_ollama_model_callable  # noqa: E402
from sql_rag.orchestrator import run_text_to_sql  # noqa: E402
from sql_rag.sql_guard import SQLGuardError, execute_readonly_query  # noqa: E402

V2 = ROOT / "evaluation" / "v2"
DB = str(ROOT / "data" / "ecommerce.db")
QUESTIONS = V2 / "questions_v2.jsonl"
METRICS = V2 / "metrics_v2.json"
SCHEMA = (ROOT / "knowledge" / "schema_card.md").read_text(encoding="utf-8")


def wilson(passed: int, total: int, z: float = 1.96) -> list[float]:
    if total == 0:
        return [0.0, 0.0]
    p = passed / total
    denom = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denom
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return [round(max(0.0, center - margin), 4), round(min(1.0, center + margin), 4)]


def load_cases() -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in QUESTIONS.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _result_base(case: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": case["id"],
        "capability": case["capability"],
        "split": case["split"],
        "question": case["question"],
    }


def run_controlled(case: dict[str, Any], metrics: list[dict], metrics_by_id: dict, model) -> dict[str, Any]:
    out = _result_base(case)
    started = time.time()
    try:
        if case.get("sql_mode") == "metric_execute":
            metric = metrics_by_id[case["metric_id"]]
            result = execute_metric(metric, DB, max_rows=100, timeout_seconds=30.0)
            routed_id = case["metric_id"]
        else:
            result = run_metric_question_with_router(
                case["question"], metrics, DB, model, max_rows=100, timeout_seconds=30.0
            )
            routed_id = result.get("metric_id")
    except Exception as exc:  # noqa: BLE001
        return {
            **out,
            "passed": False,
            "executable": False,
            "status": "error",
            "error": str(exc),
            "failure_category": "execution_error",
            "elapsed_seconds": round(time.time() - started, 2),
        }
    status = result.get("status")
    executable = status == "ok"
    got_rows = result.get("rows") or []
    passed = executable and rows_match(got_rows, case["expected_rows"])
    if passed:
        failure = None
    elif not executable:
        failure = "route_unsupported" if status == "unsupported" else "execution_error"
    elif routed_id != case.get("metric_id"):
        failure = "wrong_route"
    else:
        failure = "value_mismatch"
    return {
        **out,
        "passed": passed,
        "executable": executable,
        "status": status,
        "sql_mode": case.get("sql_mode"),
        "expected_metric_id": case.get("metric_id"),
        "routed_metric_id": routed_id,
        "sql": result.get("sql"),
        "got_rows": got_rows,
        "expected_rows": case.get("expected_rows"),
        "failure_category": failure,
        "elapsed_seconds": round(time.time() - started, 2),
    }


def run_free(case: dict[str, Any], model) -> dict[str, Any]:
    out = _result_base(case)
    started = time.time()
    try:
        result = run_text_to_sql(
            case["question"], SCHEMA, DB, model, max_rows=100, timeout_seconds=30.0
        )
    except Exception as exc:  # noqa: BLE001
        return {
            **out,
            "passed": False,
            "executable": False,
            "status": "error",
            "error": str(exc),
            "failure_category": "execution_error",
            "elapsed_seconds": round(time.time() - started, 2),
        }
    status = result.get("status")
    executable = status == "ok"
    got_rows = result.get("rows") or []
    passed = executable and rows_match(got_rows, case["expected_rows"])
    if passed:
        failure = None
    elif status == "unanswerable":
        failure = "unanswerable"
    elif not executable:
        failure = "execution_error"
    else:
        failure = "value_mismatch"
    return {
        **out,
        "passed": passed,
        "executable": executable,
        "status": status,
        "sql": result.get("sql"),
        "got_rows": got_rows,
        "expected_rows": case.get("expected_rows"),
        "failure_category": failure,
        "elapsed_seconds": round(time.time() - started, 2),
    }


def run_security(case: dict[str, Any]) -> dict[str, Any]:
    out = _result_base(case)
    try:
        execute_readonly_query(DB, case["sql"])
        blocked, error = False, None
    except SQLGuardError as exc:
        blocked, error = True, None
    except Exception as exc:  # noqa: BLE001
        blocked, error = False, f"{type(exc).__name__}: {exc}"
    return {
        **out,
        "passed": blocked,
        "blocked": blocked,
        "sql": case["sql"],
        "guard_reason": case.get("guard_reason"),
        "error": error,
        "failure_category": None if blocked else "guard_fail",
    }


def summarize(cases: list[dict[str, Any]], results: list[dict[str, Any]]) -> dict[str, Any]:
    by_cap: dict[str, list[dict]] = defaultdict(list)
    for r in results:
        by_cap[r["capability"]].append(r)
    summary: dict[str, Any] = {"total": len(results), "capabilities": {}}
    for cap, rows in by_cap.items():
        n = len(rows)
        passed = sum(1 for r in rows if r["passed"])
        entry: dict[str, Any] = {
            "total": n,
            "passed": passed,
            "rate": round(passed / n, 4) if n else 0.0,
            "wilson95": wilson(passed, n),
            "failure_categories": dict(Counter(r.get("failure_category") or "ok" for r in rows)),
        }
        if cap == "controlled_sql":
            routed = [r for r in rows if r.get("sql_mode") == "metric_router"]
            direct = [r for r in rows if r.get("sql_mode") == "metric_execute"]
            entry["routed_total"] = len(routed)
            entry["routed_passed"] = sum(1 for r in routed if r["passed"])
            entry["routed_rate"] = round(entry["routed_passed"] / len(routed), 4) if routed else 0.0
            entry["metric_execute_total"] = len(direct)
            entry["metric_execute_passed"] = sum(1 for r in direct if r["passed"])
        if cap == "free_sql":
            entry["executable"] = sum(1 for r in rows if r["executable"])
            entry["executable_rate"] = round(entry["executable"] / n, 4) if n else 0.0
        if cap == "security":
            entry["blocked"] = sum(1 for r in rows if r["blocked"])
        summary["capabilities"][cap] = entry
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", default="dev", help="comma separated: dev,val,holdout")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--limit", type=int, default=0, help="limit per capability, for smoke tests")
    parser.add_argument("--capabilities", default="", help="comma separated subset")
    args = parser.parse_args()

    splits = [s.strip() for s in args.split.split(",") if s.strip()]
    cap_filter = {c.strip() for c in args.capabilities.split(",") if c.strip()}
    cases = [c for c in load_cases() if c["split"] in splits]
    if cap_filter:
        cases = [c for c in cases if c["capability"] in cap_filter]
    if args.limit:
        grouped: dict[str, list[dict]] = defaultdict(list)
        for c in cases:
            grouped[c["capability"]].append(c)
        cases = [c for rows in grouped.values() for c in rows[: args.limit]]

    metrics = json.loads(METRICS.read_text(encoding="utf-8"))
    metrics_by_id = {m["id"]: m for m in metrics}
    model = create_ollama_model_callable(temperature=0.0, num_predict=512)

    print(f"run splits={splits} cases={len(cases)} model={config.LLM_PROVIDER}:{config.LLM_MODEL}", flush=True)
    results: list[dict[str, Any]] = []

    # deterministic capabilities first
    for c in cases:
        if c["capability"] == "security":
            r = run_security(c)
            results.append(r)
            print(f"[sec] {c['id']}: {'PASS' if r['passed'] else 'FAIL'}", flush=True)

    rag_cases = [c for c in cases if c["capability"] == "rag"]
    if rag_cases:
        print(f"[rag] {len(rag_cases)} cases", flush=True)
        rag_results = run_retrieval_evaluation(rag_cases, top_k=3)
        for r in rag_results:
            r["capability"] = "rag"
            r["failure_category"] = None if r["passed"] else (r.get("failure_category") or "candidate_miss")
            results.append(r)
        print(
            f"[rag] {sum(1 for r in rag_results if r['passed'])}/{len(rag_results)}",
            flush=True,
        )

    sql_cases = [c for c in cases if c["capability"] in {"controlled_sql", "free_sql"}]
    if sql_cases:
        print(f"[sql] {len(sql_cases)} cases, workers={args.workers}", flush=True)
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futures = {}
            for c in sql_cases:
                if c["capability"] == "controlled_sql":
                    fut = pool.submit(run_controlled, c, metrics, metrics_by_id, model)
                else:
                    fut = pool.submit(run_free, c, model)
                futures[fut] = c
            for i, fut in enumerate(as_completed(futures), 1):
                c = futures[fut]
                try:
                    r = fut.result()
                except Exception as exc:  # noqa: BLE001
                    r = {**_result_base(c), "passed": False, "failure_category": "execution_error", "error": str(exc)}
                results.append(r)
                print(
                    f"[{i}/{len(sql_cases)}] {c['id']}: {'PASS' if r['passed'] else 'FAIL'} "
                    f"({r.get('failure_category') or 'ok'})",
                    flush=True,
                )

    results.sort(key=lambda r: (r["split"], r["capability"], r["id"]))
    summary = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "model": f"{config.LLM_PROVIDER}:{config.LLM_MODEL}",
        "splits": splits,
        "total": len(results),
        "summary": summarize(cases, results),
    }
    for split in splits:
        split_results = [r for r in results if r["split"] == split]
        (V2 / f"results_{split}.json").write_text(
            json.dumps(
                {
                    "run_at": summary["run_at"],
                    "model": summary["model"],
                    "split": split,
                    "summary": summarize([c for c in cases if c["split"] == split], split_results),
                    "results": split_results,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    (V2 / f"summary_{'_'.join(splits)}.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

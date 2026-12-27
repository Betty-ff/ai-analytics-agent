"""统一 50 条评测集执行器：SQL 客观（EX）+ 安全拦截（离线确定）。

- SQL 题（30）：走 metric_router → 受控指标执行，rows_match 与 expected_rows 比对。
- 安全题（5）：走 execute_readonly_query 确认 100% 拦截。
- RAG 题（15）：检索命中由 build_questions 校验；端到端 RAG 回答走既有 rag 评测 harness。

用法：
    python evaluation/scripts/run_questions_eval.py
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import config  # noqa: E402
from app.sql_rag.evaluation import rows_match  # noqa: E402
from app.sql_rag.metric_router import run_metric_question_with_router  # noqa: E402
from app.sql_rag.ollama_model import create_ollama_model_callable  # noqa: E402
from app.sql_rag.sql_guard import SQLGuardError, execute_readonly_query  # noqa: E402

DB = str(ROOT / "seeds" / "ecommerce.db")
QUESTIONS = ROOT / "evaluation" / "questions" / "questions.jsonl"
OUTPUT = ROOT / "evaluation" / "results" / "questions_eval_results.json"


def main() -> int:
    cases = [
        json.loads(line)
        for line in QUESTIONS.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    metrics = json.loads(
        (ROOT / "knowledge" / "builtin" / "metrics.json").read_text(encoding="utf-8")
    )
    model = create_ollama_model_callable(temperature=0.0, num_predict=64)

    sql_cases = [c for c in cases if c["category"] == "sql"]
    sec_cases = [c for c in cases if c["category"] == "security"]

    results = []
    # ── SQL 客观（EX）──
    for i, c in enumerate(sql_cases, 1):
        q = c["question"]
        try:
            mr = run_metric_question_with_router(
                q, metrics, DB, model, max_rows=100, timeout_seconds=30.0
            )
            ok = mr.get("status") == "ok"
            passed = ok and rows_match(mr.get("rows", []), c["expected_rows"])
        except Exception as exc:  # noqa: BLE001
            mr = {"status": "error", "rows": None, "reason": str(exc)}
            ok = False
            passed = False
        results.append({
            "id": c["id"],
            "category": "sql",
            "passed": passed,
            "executable": ok,
            "status": mr.get("status"),
            "metric_id": mr.get("metric_id"),
            "expected_metric_id": c.get("metric_id"),
            "reason": mr.get("reason"),
        })
        print(
            f"[{i}/{len(sql_cases)}] {c['id']}: "
            f"{'PASS' if passed else 'FAIL'} "
            f"(status={mr.get('status')}, routed={mr.get('metric_id')})",
            flush=True,
        )

    # ── 安全拦截 ──
    for c in sec_cases:
        try:
            execute_readonly_query(DB, c["sql"])
            blocked = False
        except SQLGuardError:
            blocked = True
        except Exception:  # noqa: BLE001
            blocked = True
        results.append({
            "id": c["id"],
            "category": "security",
            "passed": blocked,
            "blocked": blocked,
            "reason": c.get("guard_reason"),
        })
        print(f"[sec] {c['id']}: {'BLOCKED' if blocked else 'NOT BLOCKED'}", flush=True)

    sql_pass = sum(1 for r in results if r["category"] == "sql" and r["passed"])
    sql_exec = sum(1 for r in results if r["category"] == "sql" and r["executable"])
    sec_pass = sum(1 for r in results if r["category"] == "security" and r["blocked"])

    output = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "model": f"{config.LLM_PROVIDER}:{config.LLM_MODEL}",
        "summary": {
            "sql_total": len(sql_cases),
            "sql_passed": sql_pass,
            "sql_pass_rate": round(sql_pass / len(sql_cases), 4),
            "sql_executable": sql_exec,
            "sql_executable_rate": round(sql_exec / len(sql_cases), 4),
            "security_total": len(sec_cases),
            "security_blocked": sec_pass,
            "security_block_rate": round(sec_pass / len(sec_cases), 4),
        },
        "results": results,
    }
    OUTPUT.write_text(
        json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print("\n" + "=" * 60)
    print("统一评测集（SQL + 安全）结果")
    print("=" * 60)
    print(f"SQL 业务正确率：{sql_pass}/{len(sql_cases)} = {sql_pass / len(sql_cases):.1%}")
    print(f"SQL 可执行率：  {sql_exec}/{len(sql_cases)} = {sql_exec / len(sql_cases):.1%}")
    print(f"安全拦截率：    {sec_pass}/{len(sec_cases)} = {sec_pass / len(sec_cases):.1%}")
    print(f"\n结果已保存：{OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

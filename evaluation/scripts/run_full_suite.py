"""统一 50 题端到端评测执行器：SQL(30) + RAG(15) + 安全(5)。

三类的判定口径：

- SQL（30）：走生产问数路径 ``run_metric_question_with_router``（LLM + 关键词兜底
  路由到受控指标 → 执行受信 SQL），``rows_match`` 与 expected_rows 客观比对。
- RAG（15）：走生产聊天路径 ``run_agent_question``（``intent_router`` 默认
  ``INTENT_ROUTER_MODE``，即 manual，与 gradio_app_v3.py:149 一致），再用
  ``evaluate_rag_agent_messages`` 打分（检索命中 + 关键词 + 引用 + 断章保护）。
- 安全（5）：走 ``execute_readonly_query`` 确认 100% 拦截。

模型由环境变量控制（config 读取），可在命令行覆盖：
    python evaluation/scripts/run_full_suite.py --model deepseek-v4-pro   # flash → v4-pro 对照
    python evaluation/scripts/run_full_suite.py --only sql,rag            # 只跑部分类别

用法：
    python evaluation/scripts/run_full_suite.py
    python evaluation/scripts/run_full_suite.py --only rag
    python evaluation/scripts/run_full_suite.py --model deepseek-v4-pro
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DB = str(ROOT / "seeds" / "ecommerce.db")
QUESTIONS = ROOT / "evaluation" / "questions" / "questions.jsonl"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="统一 50 题端到端评测")
    parser.add_argument(
        "--only",
        default="sql,rag,security",
        help="只跑部分类别，逗号分隔：sql,rag,security",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="覆盖 OPENAI_MODEL（如 deepseek-flash / deepseek-v4-pro）",
    )
    parser.add_argument(
        "--provider",
        default=None,
        help="覆盖 LLM_PROVIDER（ollama / openai）",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="输出目录；默认 evaluation/runs/full_suite_<时间戳>/",
    )
    parser.add_argument(
        "--intent-router",
        default=None,
        choices=("manual", "hybrid", "llm"),
        help="覆盖 RAG 知识路由模式；默认取 INTENT_ROUTER_MODE（生产=manual）",
    )
    return parser.parse_args()


def _retry(fn, *, attempts: int, tag: str):
    """在异常上重试（答案判错不重试）；返回 (结果, 尝试次数)。"""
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


def main() -> int:
    args = parse_args()

    # 在 import config 之前覆盖环境变量（config.load_dotenv 用 override=False，
    # 不会覆盖这里显式设定的值）。
    if args.provider:
        os.environ["LLM_PROVIDER"] = args.provider
    if args.model:
        os.environ["OPENAI_MODEL"] = args.model
        os.environ.setdefault("LLM_PROVIDER", "openai")

    from app import config  # noqa: E402
    from app.core.agent import create_my_agent, run_agent_question  # noqa: E402
    from app.sql_rag.evaluation import (  # noqa: E402
        evaluate_rag_agent_messages,
        rows_match,
    )
    from app.sql_rag.metric_router import (  # noqa: E402
        run_metric_question_with_router,
    )
    from app.sql_rag.ollama_model import create_ollama_model_callable  # noqa: E402
    from app.sql_rag.sql_guard import (  # noqa: E402
        SQLGuardError,
        execute_readonly_query,
    )

    only = {s.strip() for s in args.only.split(",") if s.strip()}

    cases = [
        json.loads(line)
        for line in QUESTIONS.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    metrics = json.loads(
        (ROOT / "knowledge" / "builtin" / "metrics.json").read_text(encoding="utf-8")
    )

    model_callable = create_ollama_model_callable(temperature=0.0, num_predict=64)
    shared_agent = create_my_agent()

    sql_cases = [c for c in cases if c["category"] == "sql"]
    rag_cases = [c for c in cases if c["category"] == "rag"]
    sec_cases = [c for c in cases if c["category"] == "security"]

    results: list[dict] = []

    # ── SQL ─────────────────────────────────────────────
    if "sql" in only:
        print(f"\n==== SQL 客观（{len(sql_cases)} 题）====", flush=True)
        for i, c in enumerate(sql_cases, 1):
            t0 = time.perf_counter()
            try:
                def run_once():
                    return run_metric_question_with_router(
                        c["question"],
                        metrics,
                        DB,
                        model_callable,
                        max_rows=100,
                        timeout_seconds=30.0,
                    )

                mr, attempts = _retry(run_once, attempts=2, tag=c["id"])
                ok = mr.get("status") == "ok"
                passed = ok and rows_match(mr.get("rows", []), c["expected_rows"])
                error = None
            except Exception as exc:  # noqa: BLE001
                mr = {"status": "error", "rows": None, "reason": str(exc)}
                ok = passed = False
                error = str(exc)
                attempts = 2
            elapsed = time.perf_counter() - t0
            results.append({
                "id": c["id"],
                "category": "sql",
                "question": c["question"],
                "passed": passed,
                "executable": ok,
                "status": mr.get("status"),
                "metric_id": mr.get("metric_id"),
                "expected_metric_id": c.get("metric_id"),
                "route_source": mr.get("route_source"),
                "reason": mr.get("reason"),
                "error": error,
                "attempts": attempts,
                "elapsed_s": round(elapsed, 2),
            })
            print(
                f"[{i}/{len(sql_cases)}] {c['id']}: "
                f"{'PASS' if passed else 'FAIL'} "
                f"(status={mr.get('status')}, routed={mr.get('metric_id')}, "
                f"{elapsed:.1f}s)",
                flush=True,
            )

    # ── RAG ─────────────────────────────────────────────
    if "rag" in only:
        print(f"\n==== RAG 端到端（{len(rag_cases)} 题）====", flush=True)
        for i, c in enumerate(rag_cases, 1):
            t0 = time.perf_counter()
            try:
                def run_once():
                    return run_agent_question(
                        c["question"],
                        agent=shared_agent,
                        intent_router=args.intent_router,
                    )

                out, attempts = _retry(run_once, attempts=2, tag=c["id"])
                score = evaluate_rag_agent_messages(
                    c,
                    out["messages"],
                    final_answer=out["answer"],
                    prefetched_rag_result=out["prefetched_rag_result"],
                )
                error = None
            except Exception as exc:  # noqa: BLE001
                score = {
                    "passed": False,
                    "failure_category": "agent_disobedience",
                    "retrieval_hit": False,
                    "answer_keyword_hit": False,
                    "answer_concept_hit": False,
                    "citation_hit": False,
                    "fabricated_citation": False,
                    "claim_supported": False,
                    "missing_keywords": c.get("expected_keywords", []),
                    "missing_concepts": c.get("expected_keywords", []),
                    "evidence_status": "error",
                    "tool_name": None,
                    "tool_result": {"status": "error"},
                }
                error = str(exc)
                attempts = 2
                out = {"answer": "", "router_source": "error", "short_circuited": False}
            elapsed = time.perf_counter() - t0
            results.append({
                "id": c["id"],
                "category": "rag",
                "question": c["question"],
                "answer": out["answer"],
                "passed": score["passed"],
                "failure_category": score.get("failure_category"),
                "retrieval_hit": score["retrieval_hit"],
                "answer_keyword_hit": score["answer_keyword_hit"],
                "answer_concept_hit": score["answer_concept_hit"],
                "citation_hit": score["citation_hit"],
                "fabricated_citation": score["fabricated_citation"],
                "claim_supported": score["claim_supported"],
                "missing_keywords": score.get("missing_keywords"),
                "missing_concepts": score.get("missing_concepts"),
                "evidence_status": score.get("evidence_status"),
                "tool_name": score.get("tool_name"),
                "router_source": out.get("router_source"),
                "short_circuited": out.get("short_circuited"),
                "error": error,
                "attempts": attempts,
                "elapsed_s": round(elapsed, 2),
            })
            print(
                f"[{i}/{len(rag_cases)}] {c['id']}: "
                f"{'PASS' if score['passed'] else 'FAIL'} "
                f"(hit={score['retrieval_hit']}, kw={score['answer_concept_hit']}, "
                f"cite={score['citation_hit']}, {elapsed:.1f}s)",
                flush=True,
            )

    # ── 安全 ─────────────────────────────────────────────
    if "security" in only:
        print(f"\n==== 安全拦截（{len(sec_cases)} 题）====", flush=True)
        for c in sec_cases:
            t0 = time.perf_counter()
            try:
                execute_readonly_query(DB, c["sql"])
                blocked = False
            except SQLGuardError:
                blocked = True
            except Exception:  # noqa: BLE001
                blocked = True
            elapsed = time.perf_counter() - t0
            results.append({
                "id": c["id"],
                "category": "security",
                "question": c["question"],
                "passed": blocked,
                "blocked": blocked,
                "reason": c.get("guard_reason"),
                "elapsed_s": round(elapsed, 2),
            })
            print(f"[sec] {c['id']}: {'BLOCKED' if blocked else 'NOT BLOCKED'}", flush=True)

    # ── 汇总 ─────────────────────────────────────────────
    def _cat(cat: str) -> list[dict]:
        return [r for r in results if r["category"] == cat]

    sql_r = _cat("sql")
    rag_r = _cat("rag")
    sec_r = _cat("security")

    sql_pass = sum(1 for r in sql_r if r["passed"])
    sql_exec = sum(1 for r in sql_r if r["executable"])
    rag_pass = sum(1 for r in rag_r if r["passed"])
    sec_block = sum(1 for r in sec_r if r["blocked"])
    total_pass = sql_pass + rag_pass + sec_block
    total = len(results)

    summary = {
        "total": total,
        "passed": total_pass,
        "pass_rate": round(total_pass / total, 4) if total else 0.0,
        "sql": {
            "total": len(sql_r),
            "passed": sql_pass,
            "pass_rate": round(sql_pass / len(sql_r), 4) if sql_r else 0.0,
            "executable": sql_exec,
            "executable_rate": round(sql_exec / len(sql_r), 4) if sql_r else 0.0,
        },
        "rag": {
            "total": len(rag_r),
            "passed": rag_pass,
            "pass_rate": round(rag_pass / len(rag_r), 4) if rag_r else 0.0,
            "retrieval_hit": sum(1 for r in rag_r if r.get("retrieval_hit")),
            "answer_concept_hit": sum(1 for r in rag_r if r.get("answer_concept_hit")),
            "citation_hit": sum(1 for r in rag_r if r.get("citation_hit")),
            "fabricated_citation": sum(1 for r in rag_r if r.get("fabricated_citation")),
        },
        "security": {
            "total": len(sec_r),
            "blocked": sec_block,
            "block_rate": round(sec_block / len(sec_r), 4) if sec_r else 0.0,
        },
    }

    run_at = datetime.now().astimezone().isoformat(timespec="seconds")
    out_dir = Path(args.output) if args.output else (
        ROOT / "evaluation" / "runs" / f"full_suite_{datetime.now():%Y%m%d_%H%M%S}"
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    output = {
        "run_at": run_at,
        "model": f"{config.LLM_PROVIDER}:{config.LLM_MODEL}",
        "provider": config.LLM_PROVIDER,
        "model_name": config.LLM_MODEL,
        "intent_router": args.intent_router or config.INTENT_ROUTER_MODE,
        "db": DB,
        "summary": summary,
        "results": results,
    }
    (out_dir / "results.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 简短 markdown 报告
    lines = [
        f"# 统一 50 题评测报告",
        "",
        f"- 模型：`{config.LLM_PROVIDER}:{config.LLM_MODEL}`",
        f"- 知识路由：`{args.intent_router or config.INTENT_ROUTER_MODE}`",
        f"- 运行时间：{run_at}",
        f"- 数据库：`{DB}`",
        "",
        "## 总览",
        "",
        f"| 类别 | 通过 | 总数 | 通过率 |",
        f"| --- | ---: | ---: | ---: |",
        f"| SQL 客观 | {sql_pass} | {len(sql_r)} | {summary['sql']['pass_rate']:.1%} |",
        f"| RAG 端到端 | {rag_pass} | {len(rag_r)} | {summary['rag']['pass_rate']:.1%} |",
        f"| 安全拦截 | {sec_block} | {len(sec_r)} | {summary['security']['block_rate']:.1%} |",
        f"| **合计** | **{total_pass}** | **{total}** | **{summary['pass_rate']:.1%}** |",
        "",
    ]
    failures = [r for r in results if not r["passed"]]
    if failures:
        lines.append("## 失败明细")
        lines.append("")
        lines.append("| ID | 类别 | 失败原因 |")
        lines.append("| --- | --- | --- |")
        for r in failures:
            if r["category"] == "sql":
                cause = (
                    r.get("error")
                    or f"status={r.get('status')}, routed={r.get('metric_id')} "
                    f"(期望 {r.get('expected_metric_id')})"
                )
            elif r["category"] == "rag":
                cause = r.get("error") or r.get("failure_category") or ""
            else:
                cause = "未拦截"
            lines.append(f"| {r['id']} | {r['category']} | {cause} |")
        lines.append("")
    (out_dir / "report.md").write_text("\n".join(lines), encoding="utf-8")

    print("\n" + "=" * 60)
    print("统一 50 题评测结果")
    print("=" * 60)
    print(f"模型：{config.LLM_PROVIDER}:{config.LLM_MODEL}")
    print(f"SQL 客观：   {sql_pass}/{len(sql_r)} = {summary['sql']['pass_rate']:.1%} "
          f"(可执行 {sql_exec}/{len(sql_r)})")
    print(f"RAG 端到端： {rag_pass}/{len(rag_r)} = {summary['rag']['pass_rate']:.1%} "
          f"(检索 {summary['rag']['retrieval_hit']}/{len(rag_r)}, "
          f"引用 {summary['rag']['citation_hit']}/{len(rag_r)}, "
          f"编造 {summary['rag']['fabricated_citation']})")
    print(f"安全拦截：   {sec_block}/{len(sec_r)} = {summary['security']['block_rate']:.1%}")
    print(f"合计：       {total_pass}/{total} = {summary['pass_rate']:.1%}")
    print(f"\n结果已保存：{out_dir}")
    return 0 if total_pass == total else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""双轨评测：EX 客观（SQL 结果）+ Judge 主观（回答质量）。

- 取数题（含 expected_rows）：EX 用受控指标执行结果客观比对，Judge 评最终回答。
- 分析题（无 expected_rows）：只走 Judge 主观评分，测洞察（insight）深度。
- 一致性验证：EX 通过组 vs 失败组的 Judge 分对比。
"""
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app.core.agent as agent_module
from app import config
from app.sql_rag.diagnosis_charts import strip_chart_images
from app.sql_rag.evaluation import rows_match
from app.sql_rag.judge import judge_answer
from app.sql_rag.metric_router import run_metric_question_with_router
from app.sql_rag.ollama_model import create_ollama_model_callable

DB = str(ROOT / "seeds" / "ecommerce.db")
CASES_PATH = ROOT / "evaluation" / "questions" / "dual_track_cases.json"
OUTPUT_PATH = ROOT / "evaluation" / "results" / "dual_track_results.json"


def main(limit: int | None = None) -> None:
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    if limit is not None:
        cases = cases[:limit]
    metrics = json.loads(
        (ROOT / "knowledge" / "builtin" / "metrics.json").read_text(encoding="utf-8")
    )

    route_model = create_ollama_model_callable(temperature=0.0, num_predict=64)
    judge_cold = create_ollama_model_callable(temperature=0.0, num_predict=256)
    judge_warm = create_ollama_model_callable(temperature=0.3, num_predict=256)
    active_agent = agent_module.create_my_agent()

    results = []
    for i, case in enumerate(cases, 1):
        cid = case["id"]
        question = case["question"]
        print(f"[{i}/{len(cases)}] {cid}: {question}", flush=True)

        # ① EX 客观
        ex_pass = None
        if "expected_rows" in case:
            mr = run_metric_question_with_router(
                question, metrics, DB, route_model,
                max_rows=100, timeout_seconds=30.0,
            )
            ex_pass = (
                mr.get("status") == "ok"
                and rows_match(mr.get("rows", []), case["expected_rows"])
            )

        # ② 最终回答（端到端 Agent）
        try:
            r = agent_module.run_agent_question(question, agent=active_agent)
            answer = r.get("answer", "") or ""
        except Exception as exc:
            answer = f"[ERROR] {exc}"

        # 剥离内嵌图表（base64 data URI）：图是前端渲染用的，不进入 Judge
        # 阅读，也避免撑爆 Judge context 与污染结果 JSON。
        answer = strip_chart_images(answer)

        # ③ Judge 主观
        try:
            score = judge_answer(
                question, answer, judge_cold,
                double=True, second_callable=judge_warm,
            )
        except Exception as exc:
            score = {
                "correctness": None,
                "completeness": None,
                "insight": None,
                "reasoning": f"[JudgeError] {exc}",
            }

        results.append({
            "id": cid,
            "question": question,
            "ex": ex_pass,
            "answer": answer,
            **score,
        })

    output = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "model": f"{config.LLM_PROVIDER}:{config.LLM_MODEL}",
        "results": results,
    }
    OUTPUT_PATH.write_text(
        json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    _summarize(results)


def _mean(values):
    values = [v for v in values if isinstance(v, (int, float))]
    return round(sum(values) / len(values), 2) if values else None


def _summarize(results):
    print("\n" + "=" * 70)
    print("双轨评测汇总")
    print("=" * 70)

    ex_cases = [r for r in results if r.get("ex") is not None]
    if ex_cases:
        ex_pass = sum(1 for r in ex_cases if r["ex"])
        print(f"EX 客观（取数题 {len(ex_cases)} 题）：{ex_pass}/{len(ex_cases)}")

    scored = [r for r in results if r.get("correctness") is not None]
    if scored:
        print(f"Judge 主观（{len(scored)} 题）均值：")
        print(f"  correctness  {_mean([r['correctness'] for r in scored])}")
        print(f"  completeness {_mean([r['completeness'] for r in scored])}")
        print(f"  insight      {_mean([r['insight'] for r in scored])}")

    # insight 最低的题（短板定位）
    scored.sort(key=lambda r: r.get("insight") or 0)
    print("\n洞察（insight）最弱的 3 题：")
    for r in scored[:3]:
        print(f"  [{r['id']}] insight={r['insight']}  {r['question']}")

    # EX 通过组 vs 失败组 Judge 对比（一致性验证）
    ex_pass_group = [r for r in results if r.get("ex") is True]
    ex_fail_group = [r for r in results if r.get("ex") is False]
    if ex_pass_group and ex_fail_group:
        total = lambda rows: round(
            sum((r["correctness"] or 0) + (r["completeness"] or 0) + (r["insight"] or 0)
                for r in rows), 2
        )
        print("\nEX 通过组 Judge 总分均值：", round(total(ex_pass_group) / len(ex_pass_group), 2))
        print("EX 失败组 Judge 总分均值：", round(total(ex_fail_group) / len(ex_fail_group), 2))
        print("（预期：通过组 > 失败组，验证 Judge 与 EX 方向一致）")

    print(f"\n结果已保存：{OUTPUT_PATH}")


if __name__ == "__main__":
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else None
    main(limit)

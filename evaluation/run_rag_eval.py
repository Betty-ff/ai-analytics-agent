"""Run deterministic retrieval or full Agent evaluation for RAG questions."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sql_rag.evaluation import evaluate_rag_agent_messages
from sql_rag.knowledge_base import build_knowledge_base


DOCUMENTS = {
    "metric_dictionary": ROOT / "knowledge" / "task01_metric_dictionary.md",
    "analysis_report": ROOT / "knowledge" / "task01_analysis_report.md",
    "schema_card": ROOT / "knowledge" / "schema_card.md",
    "data_limitations": ROOT / "knowledge" / "data_limitations.md",
}


def run_retrieval_evaluation(
    questions: list[dict[str, Any]],
    *,
    top_k: int,
) -> list[dict[str, Any]]:
    documents = {
        source: path.read_text(encoding="utf-8")
        for source, path in DOCUMENTS.items()
    }
    knowledge_base = build_knowledge_base(documents)
    results = []
    for case in questions:
        retrieved = knowledge_base.search(case["question"], top_k=top_k)
        passed = any(
            result.source == case["expected_source"]
            and case["expected_section"].lower()
            in result.section.lower()
            for result in retrieved
        )
        results.append(
            {
                **case,
                "passed": passed,
                "retrieved": [
                    {
                        "source": result.source,
                        "section": result.section,
                        "score": result.score,
                    }
                    for result in retrieved
                ],
            }
        )
    return results


def run_agent_evaluation(
    questions: list[dict[str, Any]],
    *,
    intent_router: str = "manual",
) -> list[dict[str, Any]]:
    from agent import (
        create_my_agent,
        finalize_answer,
        prepare_agent_question,
    )

    agent = create_my_agent()
    results = []
    for case in questions:
        try:
            prepared_question, prefetched_result = prepare_agent_question(
                case["question"],
                intent_router=intent_router,
            )
            response = agent.invoke(
                {
                    "messages": [
                        {
                            "role": "user",
                            "content": prepared_question,
                        }
                    ]
                }
            )
            messages = response.get("messages", [])
            answer = finalize_answer(
                messages,
                rag_tool_results=(
                    [prefetched_result]
                    if prefetched_result
                    else None
                ),
            )
            result = evaluate_rag_agent_messages(
                case,
                messages,
                final_answer=answer,
                prefetched_rag_result=prefetched_result,
            )
            result["error"] = None
            result["intent_router"] = intent_router
        except Exception as exc:
            result = {
                "id": case["id"],
                "question": case["question"],
                "answer": "",
                "tool_name": None,
                "tool_result": {"status": "error", "results": []},
                "retrieval_hit": False,
                "answer_keyword_hit": False,
                "citation_hit": False,
                "fabricated_citation": False,
                "missing_keywords": case.get("expected_keywords", []),
                "passed": False,
                "error": str(exc),
                "intent_router": intent_router,
            }
        results.append(result)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Run RAG evaluation")
    parser.add_argument(
        "--mode",
        choices=("retrieval", "agent"),
        default="retrieval",
        help="retrieval checks Top-K search; agent runs the real Agent",
    )
    parser.add_argument(
        "--questions",
        type=Path,
        default=ROOT / "evaluation" / "rag_questions.json",
    )
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument(
        "--intent-router",
        choices=("manual", "hybrid"),
        default="manual",
    )
    args = parser.parse_args()

    questions = json.loads(args.questions.read_text(encoding="utf-8"))
    if args.mode == "agent":
        results = run_agent_evaluation(
            questions,
            intent_router=args.intent_router,
        )
    else:
        results = run_retrieval_evaluation(questions, top_k=args.top_k)

    passed_count = sum(1 for result in results if result["passed"])
    output = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "mode": args.mode,
        "top_k": args.top_k,
        "total": len(results),
        "passed": passed_count,
        "failed": len(results) - passed_count,
        "pass_rate": round(passed_count / len(results), 4) if results else 0.0,
        "results": results,
    }
    if args.mode == "agent":
        output["intent_router"] = args.intent_router
        output["retrieval_passed"] = sum(
            1 for result in results if result["retrieval_hit"]
        )
        output["answer_keyword_passed"] = sum(
            1 for result in results if result["answer_keyword_hit"]
        )
        output["citation_passed"] = sum(
            1 for result in results if result["citation_hit"]
        )
        output["fabricated_citations"] = sum(
            1 for result in results if result["fabricated_citation"]
        )

    output_path = args.output or (
        ROOT / "evaluation" / "rag_agent_results.json"
        if args.mode == "agent"
        else ROOT / "evaluation" / "rag_baseline_results.json"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(output, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

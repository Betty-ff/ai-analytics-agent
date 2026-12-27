"""Run deterministic retrieval or full Agent evaluation for RAG questions."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.sql_rag.evaluation import evaluate_rag_agent_messages
from app.sql_rag.embedding import (
    create_embedding_provider,
    preflight_embedding_provider,
)
from app.sql_rag.knowledge_base import build_knowledge_base
from app.sql_rag.llm_reranker import create_llm_reranker
from app.sql_rag.rag_tool import create_knowledge_search_tool
from app.sql_rag.rag_tool import (
    format_insufficient_evidence_answer,
    is_insufficient_evidence,
)
from app.config import (
    HYBRID_RERANKER_MODE,
    LEGACY_SECTION_RULES_ENABLED,
    RETRIEVAL_STRATEGY,
)


DOCUMENTS = {
    "metric_dictionary": ROOT / "knowledge" / "builtin" / "task01_metric_dictionary.md",
    "analysis_report": ROOT / "knowledge" / "builtin" / "task01_analysis_report.md",
    "schema_card": ROOT / "knowledge" / "builtin" / "schema_card.md",
    "data_limitations": ROOT / "knowledge" / "builtin" / "data_limitations.md",
}


def run_retrieval_evaluation(
    questions: list[dict[str, Any]],
    *,
    top_k: int,
    embedding_provider=None,
) -> list[dict[str, Any]]:
    documents = {
        source: path.read_text(encoding="utf-8")
        for source, path in DOCUMENTS.items()
    }
    knowledge_base = _build_hybrid_knowledge_base(
        documents,
        embedding_provider=embedding_provider,
    )
    results = []
    for case in questions:
        retrieved = knowledge_base.search(
            case["question"],
            top_k=top_k,
            candidate_k=32,
        )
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
                "failure_category": None if passed else "candidate_miss",
                "retrieved": [
                    {
                        "source": result.source,
                        "section": result.section,
                        "score": result.score,
                        "score_components": dict(
                            result.score_components
                        ),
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
    from app.core.agent import (
        create_my_agent,
        finalize_answer,
        prepare_agent_question,
    )

    agent = create_my_agent()
    results = []
    for case in questions:
        try:
            prepared_question, prefetched_result, plan = prepare_agent_question(
                case["question"],
                intent_router=intent_router,
                return_trace=True,
            )
            if is_insufficient_evidence(prefetched_result):
                answer = format_insufficient_evidence_answer(
                    prefetched_result
                )
                messages = [
                    {
                        "type": "human",
                        "content": case["question"],
                    },
                    {"type": "ai", "content": answer},
                ]
            else:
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
            result["router_source"] = plan.router_source
            result["knowledge_plan"] = plan.to_dict()
        except Exception as exc:
            result = {
                "id": case["id"],
                "question": case["question"],
                "answer": "",
                "tool_name": None,
                "tool_result": {"status": "error", "results": []},
                "retrieval_hit": False,
                "answer_keyword_hit": False,
                "answer_concept_hit": False,
                "citation_hit": False,
                "fabricated_citation": False,
                "missing_keywords": case.get("expected_keywords", []),
                "missing_concepts": case.get("expected_keywords", []),
                "passed": False,
                "failure_category": "agent_disobedience",
                "error": str(exc),
                "intent_router": intent_router,
                "router_source": "error",
                "knowledge_plan": None,
            }
        results.append(result)
    return results


def run_evidence_evaluation(
    questions: list[dict[str, Any]],
    *,
    top_k: int,
    embedding_provider=None,
) -> list[dict[str, Any]]:
    documents = {
        source: path.read_text(encoding="utf-8")
        for source, path in DOCUMENTS.items()
    }
    knowledge_tool = create_knowledge_search_tool(
        _build_hybrid_knowledge_base(
            documents,
            embedding_provider=embedding_provider,
        ),
        top_k=max(top_k, 5),
    )
    results = []
    for case in questions:
        payload = json.loads(
            knowledge_tool.invoke({"question": case["question"]})
        )
        expected_statuses = list(case.get("expected_statuses") or [])
        actual_status = str(payload.get("status", ""))
        accepted_statuses = (
            expected_statuses
            or ["ok", "weak_evidence"]
        )
        passed = actual_status in accepted_statuses
        failure_category = None
        if not passed:
            failure_category = (
                "evidence_false_positive"
                if actual_status == "ok"
                else "evidence_false_negative"
            )
        results.append(
            {
                **case,
                "passed": passed,
                "failure_category": failure_category,
                "actual_status": actual_status,
                "reason": payload.get("reason"),
                "evidence": payload.get("evidence"),
                "results": payload.get("results", []),
            }
        )
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Run RAG evaluation")
    parser.add_argument(
        "--mode",
        choices=("retrieval", "agent", "evidence"),
        default="retrieval",
        help=(
            "retrieval checks Top-K search; agent runs the real Agent; "
            "evidence checks sufficiency status"
        ),
    )
    parser.add_argument(
        "--questions",
        type=Path,
        default=ROOT / "evaluation" / "questions" / "rag_questions.json",
    )
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument(
        "--intent-router",
        choices=("llm", "manual", "hybrid"),
        default="llm",
    )
    parser.add_argument(
        "--allow-hash-fallback",
        action="store_true",
        help="仅用于离线诊断，hash fallback 不计为正式验收。",
    )
    args = parser.parse_args()

    questions = json.loads(args.questions.read_text(encoding="utf-8"))
    embedding_provider = create_embedding_provider()
    embedding_report = preflight_embedding_provider(
        embedding_provider,
        allow_fallback=args.allow_hash_fallback,
    )
    if args.mode == "agent":
        results = run_agent_evaluation(
            questions,
            intent_router=args.intent_router,
        )
    elif args.mode == "evidence":
        results = run_evidence_evaluation(
            questions,
            top_k=args.top_k,
            embedding_provider=embedding_provider,
        )
    else:
        results = run_retrieval_evaluation(
            questions,
            top_k=args.top_k,
            embedding_provider=embedding_provider,
        )

    passed_count = sum(1 for result in results if result["passed"])
    output = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "mode": args.mode,
        "top_k": args.top_k,
        "retrieval_strategy": RETRIEVAL_STRATEGY,
        "embedding_provider": embedding_report["provider"],
        "embedding_model": embedding_report["model"],
        "embedding_dimensions": embedding_report["dimensions"],
        "embedding_fallback": embedding_report["is_fallback"],
        "embedding_error": "",
        "reranker_mode": HYBRID_RERANKER_MODE,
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
        output["answer_concept_passed"] = sum(
            1 for result in results if result["answer_concept_hit"]
        )
        output["citation_passed"] = sum(
            1 for result in results if result["citation_hit"]
        )
        output["fabricated_citations"] = sum(
            1 for result in results if result["fabricated_citation"]
        )
    elif args.mode == "evidence":
        output["status_counts"] = {
            status: sum(
                1
                for result in results
                if result["actual_status"] == status
            )
            for status in sorted(
                {result["actual_status"] for result in results}
            )
        }

    output_path = args.output or (
        ROOT / "evaluation" / "results" / "rag_agent_results.json"
        if args.mode == "agent"
        else (
            ROOT / "evaluation" / "results" / "rag_evidence_challenge_results.json"
            if args.mode == "evidence"
            else ROOT / "evaluation" / "results" / "rag_baseline_results.json"
        )
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(output, ensure_ascii=False))
    return 0


def _build_hybrid_knowledge_base(
    documents: dict[str, str],
    *,
    embedding_provider=None,
):
    return build_knowledge_base(
        documents,
        embedding_provider=embedding_provider or create_embedding_provider(),
        retrieval_strategy=RETRIEVAL_STRATEGY,
        legacy_section_rules_enabled=LEGACY_SECTION_RULES_ENABLED,
        reranker=create_llm_reranker(),
    )


if __name__ == "__main__":
    raise SystemExit(main())

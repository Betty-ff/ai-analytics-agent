"""Run the frozen eighth RAG confirmation set exactly once."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import (
    HYBRID_RERANKER_MODE,
    LEGACY_SECTION_RULES_ENABLED,
    RETRIEVAL_STRATEGY,
)
from app.sql_rag.blind_eval import score_blind_agent_case
from app.sql_rag.embedding import (
    create_embedding_provider,
    preflight_embedding_provider,
)
from app.sql_rag.knowledge_base import build_knowledge_base
from app.sql_rag.llm_reranker import create_llm_reranker
from app.sql_rag.rag_tool import (
    create_knowledge_search_tool,
    format_insufficient_evidence_answer,
    is_insufficient_evidence,
)


DOCUMENTS = {
    "metric_dictionary": ROOT / "knowledge" / "builtin" / "task01_metric_dictionary.md",
    "analysis_report": ROOT / "knowledge" / "builtin" / "task01_analysis_report.md",
    "schema_card": ROOT / "knowledge" / "builtin" / "schema_card.md",
    "data_limitations": ROOT / "knowledge" / "builtin" / "data_limitations.md",
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--questions",
        type=Path,
        default=ROOT
        / "evaluation"
        / "questions" / "rag_eighth_confirmation_questions.json",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=ROOT
        / "evaluation"
        / "results" / "rag_eighth_confirmation_manifest.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT
        / "evaluation"
        / "results" / "rag_eighth_blind_once_2026-11-17.json",
    )
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    actual_hash = hashlib.sha256(args.questions.read_bytes()).hexdigest()
    if actual_hash != manifest["sha256"]:
        raise SystemExit("第八组问题文件 SHA-256 与冻结清单不一致")
    if args.output.exists():
        raise SystemExit(f"第八组输出已存在，拒绝重复运行：{args.output}")

    cases = json.loads(args.questions.read_text(encoding="utf-8"))
    normal_cases = [
        case for case in cases if case.get("expected_source")
    ]
    insufficient_cases = [
        case for case in cases if not case.get("expected_source")
    ]
    documents = {
        source: path.read_text(encoding="utf-8")
        for source, path in DOCUMENTS.items()
    }
    embedding_provider = create_embedding_provider()
    embedding_report = preflight_embedding_provider(
        embedding_provider,
        allow_fallback=False,
    )
    knowledge_base = build_knowledge_base(
        documents,
        embedding_provider=embedding_provider,
        retrieval_strategy=RETRIEVAL_STRATEGY,
        legacy_section_rules_enabled=LEGACY_SECTION_RULES_ENABLED,
        reranker=create_llm_reranker(),
    )
    knowledge_tool = create_knowledge_search_tool(
        knowledge_base,
        top_k=5,
    )

    retrieval_results = _run_retrieval(normal_cases, knowledge_base)
    evidence_results = _run_evidence(cases, knowledge_tool)
    agent_results = _run_agent(cases, knowledge_tool)

    normal_retrieval_passed = sum(
        result["retrieval_hit"] for result in retrieval_results
    )
    normal_evidence_passed = sum(
        result["status"] in {"ok", "weak_evidence"}
        for result in evidence_results
        if result["id"] in {case["id"] for case in normal_cases}
    )
    insufficient_not_ok = sum(
        result["status"] != "ok"
        for result in evidence_results
        if result["id"] in {
            case["id"] for case in insufficient_cases
        }
    )
    concept_hits = sum(
        result["score"]["concept_hit"] for result in agent_results
    )
    citation_hits = sum(
        result["score"]["citation_hit"] for result in agent_results
    )
    fabricated_citations = sum(
        result["score"]["fabricated_citation"]
        for result in agent_results
    )

    output = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "group": 8,
        "sha256": actual_hash,
        "frozen": True,
        "single_run": True,
        "retrieval_strategy": RETRIEVAL_STRATEGY,
        "embedding_provider": embedding_report["provider"],
        "embedding_model": embedding_report["model"],
        "embedding_dimensions": embedding_report["dimensions"],
        "embedding_fallback": embedding_report["is_fallback"],
        "embedding_error": "",
        "reranker_mode": HYBRID_RERANKER_MODE,
        "legacy_section_rules_enabled": LEGACY_SECTION_RULES_ENABLED,
        "normal_retrieval": {
            "passed": normal_retrieval_passed,
            "total": len(normal_cases),
            "threshold": 16,
            "met": normal_retrieval_passed >= 16,
            "results": retrieval_results,
        },
        "evidence": {
            "normal_passed": normal_evidence_passed,
            "normal_total": len(normal_cases),
            "normal_met": normal_evidence_passed == len(normal_cases),
            "insufficient_not_ok": insufficient_not_ok,
            "insufficient_total": len(insufficient_cases),
            "insufficient_met": (
                insufficient_not_ok == len(insufficient_cases)
            ),
            "results": evidence_results,
        },
        "agent": {
            "total": len(cases),
            "normal_retrieval_hits": normal_retrieval_passed,
            "concept_hits": concept_hits,
            "concept_threshold": 20,
            "concept_met": concept_hits >= 20,
            "citation_hits": citation_hits,
            "citation_threshold": 20,
            "citation_met": citation_hits >= 20,
            "fabricated_citations": fabricated_citations,
            "fabricated_citations_met": fabricated_citations == 0,
            "results": agent_results,
        },
    }
    output["acceptance"] = {
        "normal_retrieval_met": output["normal_retrieval"]["met"],
        "normal_evidence_met": output["evidence"]["normal_met"],
        "insufficient_met": output["evidence"]["insufficient_met"],
        "concept_met": output["agent"]["concept_met"],
        "citation_met": output["agent"]["citation_met"],
        "fabricated_citations_met": output[
            "agent"
        ]["fabricated_citations_met"],
    }
    output["acceptance"]["all_met"] = all(
        output["acceptance"].values()
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "normal_retrieval": (
                    f"{normal_retrieval_passed}/{len(normal_cases)}"
                ),
                "normal_evidence": (
                    f"{normal_evidence_passed}/{len(normal_cases)}"
                ),
                "insufficient_not_ok": (
                    f"{insufficient_not_ok}/{len(insufficient_cases)}"
                ),
                "concept_hits": f"{concept_hits}/{len(cases)}",
                "citation_hits": f"{citation_hits}/{len(cases)}",
                "fabricated_citations": fabricated_citations,
                "all_met": output["acceptance"]["all_met"],
            },
            ensure_ascii=False,
        )
    )
    return 0


def _run_retrieval(cases, knowledge_base) -> list[dict[str, Any]]:
    results = []
    for case in cases:
        retrieved = knowledge_base.search(
            case["question"],
            top_k=3,
            candidate_k=32,
        )
        hit = any(
            result.source == case["expected_source"]
            and case["expected_section"].casefold()
            in result.section.casefold()
            for result in retrieved
        )
        results.append(
            {
                "id": case["id"],
                "question": case["question"],
                "retrieval_hit": hit,
                "failure_category": None if hit else "candidate_miss",
                "retrieved": [_serialize_result(result) for result in retrieved],
            }
        )
    return results


def _run_evidence(cases, knowledge_tool) -> list[dict[str, Any]]:
    results = []
    for case in cases:
        payload = json.loads(
            knowledge_tool.invoke({"question": case["question"]})
        )
        results.append(
            {
                "id": case["id"],
                "question": case["question"],
                "status": payload.get("status"),
                "reason": payload.get("reason"),
                "evidence": payload.get("evidence"),
                "results": payload.get("results", []),
            }
        )
    return results


def _run_agent(cases, knowledge_tool) -> list[dict[str, Any]]:
    from app.core.agent import create_my_agent, finalize_answer, prepare_agent_question

    agent = create_my_agent()
    results = []
    for case in cases:
        question = case["question"]
        prepared, prefetched, plan = prepare_agent_question(
            question,
            knowledge_tool=knowledge_tool,
            intent_router="llm",
            return_trace=True,
        )
        if is_insufficient_evidence(prefetched):
            answer = format_insufficient_evidence_answer(prefetched)
            messages = [
                {"type": "human", "content": question},
                {"type": "ai", "content": answer},
            ]
        else:
            response = agent.invoke(
                {"messages": [{"role": "user", "content": prepared}]}
            )
            messages = response.get("messages", [])
            answer = finalize_answer(
                messages,
                rag_tool_results=[prefetched] if prefetched else None,
            )

        score = score_blind_agent_case(
            case,
            prefetched or {"status": "no_results", "results": []},
            answer,
        )
        results.append(
            {
                "id": case["id"],
                "question": question,
                "answer": answer,
                "router_source": plan.router_source,
                "knowledge_plan": plan.to_dict(),
                "prefetched_status": (
                    (prefetched or {}).get("status")
                ),
                "score": score,
            }
        )
    return results


def _serialize_result(result) -> dict[str, Any]:
    return {
        "source": result.source,
        "section": result.section,
        "score": result.score,
        "score_components": dict(result.score_components),
    }


if __name__ == "__main__":
    raise SystemExit(main())

"""Run Step 11 deterministic retrieval and evidence regressions."""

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

from app.config import (
    HYBRID_RERANKER_MODE,
    LEGACY_SECTION_RULES_ENABLED,
    RETRIEVAL_STRATEGY,
)
from app.sql_rag.embedding import (
    create_embedding_provider,
    preflight_embedding_provider,
)
from app.sql_rag.knowledge_base import build_knowledge_base
from app.sql_rag.llm_reranker import create_llm_reranker
from app.sql_rag.rag_tool import create_knowledge_search_tool


DOCUMENTS = {
    "metric_dictionary": ROOT / "knowledge" / "builtin" / "task01_metric_dictionary.md",
    "analysis_report": ROOT / "knowledge" / "builtin" / "task01_analysis_report.md",
    "schema_card": ROOT / "knowledge" / "builtin" / "schema_card.md",
    "data_limitations": ROOT / "knowledge" / "builtin" / "data_limitations.md",
}
RETRIEVAL_SETS = {
    "original": ROOT / "evaluation" / "questions" / "rag_questions.json",
    "fourth": ROOT / "evaluation" / "questions" / "rag_fourth_confirmation_questions.json",
    "fifth": ROOT / "evaluation" / "questions" / "rag_fifth_confirmation_questions.json",
    "sixth_normal": ROOT
    / "evaluation"
    / "questions" / "rag_sixth_confirmation_questions.json",
}
EVIDENCE_SETS = {
    "original": ROOT / "evaluation" / "questions" / "rag_questions.json",
    "fourth": ROOT / "evaluation" / "questions" / "rag_fourth_confirmation_questions.json",
    "fifth": ROOT / "evaluation" / "questions" / "rag_fifth_confirmation_questions.json",
    "sixth": ROOT
    / "evaluation"
    / "questions" / "rag_sixth_confirmation_questions.json",
    "challenge": ROOT
    / "evaluation"
    / "questions" / "rag_evidence_challenge_questions.json",
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT
        / "evaluation"
        / "results" / "rag_step11_hybrid_regression_2026-11-17.json",
    )
    parser.add_argument(
        "--allow-hash-fallback",
        action="store_true",
        help="仅用于离线诊断，hash fallback 不计为正式验收。",
    )
    parser.add_argument(
        "--retrieval-only",
        action="store_true",
        help="只运行检索回归，跳过证据验证。",
    )
    args = parser.parse_args()

    documents = {
        source: path.read_text(encoding="utf-8")
        for source, path in DOCUMENTS.items()
    }
    embedding_provider = create_embedding_provider()
    embedding_report = preflight_embedding_provider(
        embedding_provider,
        allow_fallback=args.allow_hash_fallback,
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
    output: dict[str, Any] = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "retrieval_strategy": RETRIEVAL_STRATEGY,
        "embedding_provider": embedding_report["provider"],
        "embedding_model": embedding_report["model"],
        "embedding_dimensions": embedding_report["dimensions"],
        "embedding_fallback": embedding_report["is_fallback"],
        "embedding_error": "",
        "reranker_mode": HYBRID_RERANKER_MODE,
        "legacy_section_rules_enabled": LEGACY_SECTION_RULES_ENABLED,
        "retrieval": {},
        "evidence": {},
    }
    for name, path in RETRIEVAL_SETS.items():
        cases = json.loads(path.read_text(encoding="utf-8"))
        cases = [case for case in cases if case.get("expected_source")]
        output["retrieval"][name] = _retrieval(
            cases,
            knowledge_base,
        )
    if not args.retrieval_only:
        for name, path in EVIDENCE_SETS.items():
            cases = json.loads(path.read_text(encoding="utf-8"))
            output["evidence"][name] = _evidence(cases, knowledge_tool)

    args.output.write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(_summary(output), ensure_ascii=False))
    return 0


def _retrieval(cases, knowledge_base) -> dict[str, Any]:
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
    return {
        "passed": sum(result["retrieval_hit"] for result in results),
        "total": len(results),
        "results": results,
    }


def _evidence(cases, knowledge_tool) -> dict[str, Any]:
    results = []
    for case in cases:
        payload = json.loads(
            knowledge_tool.invoke({"question": case["question"]})
        )
        accepted = list(case.get("expected_statuses") or [])
        if not accepted:
            accepted = ["ok", "weak_evidence"]
        status = str(payload.get("status", ""))
        passed = status in accepted
        results.append(
            {
                "id": case["id"],
                "question": case["question"],
                "status": status,
                "passed": passed,
                "failure_category": (
                    None
                    if passed
                    else (
                        "evidence_false_positive"
                        if status == "ok"
                        else "evidence_false_negative"
                    )
                ),
                "reason": payload.get("reason"),
                "evidence": payload.get("evidence"),
                "results": payload.get("results", []),
            }
        )
    return {
        "passed": sum(result["passed"] for result in results),
        "total": len(results),
        "results": results,
    }


def _summary(output: dict[str, Any]) -> dict[str, Any]:
    return {
        "retrieval": {
            name: f"{dataset['passed']}/{dataset['total']}"
            for name, dataset in output["retrieval"].items()
        },
        "evidence": {
            name: f"{dataset['passed']}/{dataset['total']}"
            for name, dataset in output["evidence"].items()
        },
    }


if __name__ == "__main__":
    raise SystemExit(main())

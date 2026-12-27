"""Compare baseline retrieval with section-metadata reranking."""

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

from app.sql_rag.knowledge_base import build_knowledge_base


DOCUMENTS = {
    "metric_dictionary": ROOT / "knowledge" / "builtin" / "task01_metric_dictionary.md",
    "analysis_report": ROOT / "knowledge" / "builtin" / "task01_analysis_report.md",
    "schema_card": ROOT / "knowledge" / "builtin" / "schema_card.md",
    "data_limitations": ROOT / "knowledge" / "builtin" / "data_limitations.md",
}
QUESTION_SETS = {
    "original": ROOT / "evaluation" / "questions" / "rag_questions.json",
    "fourth": ROOT / "evaluation" / "questions" / "rag_fourth_confirmation_questions.json",
    "fifth": ROOT / "evaluation" / "questions" / "rag_fifth_confirmation_questions.json",
    "sixth_normal": (
        ROOT / "evaluation" / "questions" / "rag_sixth_confirmation_questions.json"
    ),
}
OUTPUT_PATH = (
    ROOT
    / "evaluation"
    / "results" / "section_retrieval_experiment_2026-11-06.json"
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compare baseline and section-metadata retrieval"
    )
    parser.add_argument("--candidate-k", type=int, default=24)
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH)
    args = parser.parse_args()

    documents = {
        source: path.read_text(encoding="utf-8")
        for source, path in DOCUMENTS.items()
    }
    knowledge_base = build_knowledge_base(documents)
    output: dict[str, Any] = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "top_k": 3,
        "candidate_k": args.candidate_k,
        "datasets": {},
    }

    for name, path in QUESTION_SETS.items():
        cases = json.loads(path.read_text(encoding="utf-8"))
        if name == "sixth_normal":
            cases = [
                case for case in cases if case.get("expected_source")
            ]
        output["datasets"][name] = _run_dataset(
            cases,
            knowledge_base,
            candidate_k=args.candidate_k,
        )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(_summary(output), ensure_ascii=False))
    return 0


def _run_dataset(
    cases: list[dict[str, Any]],
    knowledge_base,
    *,
    candidate_k: int = 24,
) -> dict[str, Any]:
    results = []
    for case in cases:
        question = str(case["question"])
        baseline = knowledge_base.search(
            question,
            top_k=3,
            candidate_k=candidate_k,
            use_section_rules=False,
        )
        metadata_reranked = knowledge_base.search(
            question,
            top_k=3,
            candidate_k=candidate_k,
            use_section_rules=True,
        )
        results.append(
            {
                "id": case.get("id"),
                "category": case.get("category"),
                "question": question,
                "expected_source": case["expected_source"],
                "expected_section": case["expected_section"],
                "baseline_hit": _is_hit(case, baseline),
                "metadata_hit": _is_hit(case, metadata_reranked),
                "failure_category": (
                    None
                    if _is_hit(case, metadata_reranked)
                    else "candidate_miss"
                ),
                "baseline": _serialize_results(baseline),
                "metadata_reranked": _serialize_results(metadata_reranked),
            }
        )
    total = len(results)
    baseline_passed = sum(result["baseline_hit"] for result in results)
    metadata_passed = sum(result["metadata_hit"] for result in results)
    return {
        "total": total,
        "baseline_passed": baseline_passed,
        "metadata_passed": metadata_passed,
        "baseline_pass_rate": round(baseline_passed / total, 4) if total else 0,
        "metadata_pass_rate": round(metadata_passed / total, 4) if total else 0,
        "results": results,
    }


def _is_hit(case: dict[str, Any], results: list[Any]) -> bool:
    expected_source = str(case["expected_source"])
    expected_section = str(case["expected_section"]).casefold()
    return any(
        result.source == expected_source
        and expected_section in result.section.casefold()
        for result in results
    )


def _serialize_results(results: list[Any]) -> list[dict[str, Any]]:
    return [
        {
            "source": result.source,
            "section": result.section,
            "score": result.score,
            "score_components": dict(result.score_components),
        }
        for result in results
    ]


def _summary(output: dict[str, Any]) -> dict[str, Any]:
    return {
        name: {
            "baseline": (
                f"{dataset['baseline_passed']}/{dataset['total']}"
            ),
            "metadata": (
                f"{dataset['metadata_passed']}/{dataset['total']}"
            ),
        }
        for name, dataset in output["datasets"].items()
    }


if __name__ == "__main__":
    raise SystemExit(main())

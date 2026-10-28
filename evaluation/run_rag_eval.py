"""Run a deterministic retrieval evaluation for the local RAG knowledge base."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sql_rag.knowledge_base import build_knowledge_base


DOCUMENTS = {
    "metric_dictionary": ROOT / "knowledge" / "task01_metric_dictionary.md",
    "analysis_report": ROOT / "knowledge" / "task01_analysis_report.md",
    "schema_card": ROOT / "knowledge" / "schema_card.md",
    "data_limitations": ROOT / "knowledge" / "data_limitations.md",
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run RAG retrieval evaluation")
    parser.add_argument(
        "--questions",
        type=Path,
        default=ROOT / "evaluation" / "rag_questions.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "evaluation" / "rag_baseline_results.json",
    )
    parser.add_argument("--top-k", type=int, default=3)
    args = parser.parse_args()

    documents = {
        source: path.read_text(encoding="utf-8")
        for source, path in DOCUMENTS.items()
    }
    knowledge_base = build_knowledge_base(documents)
    questions = json.loads(args.questions.read_text(encoding="utf-8"))

    results = []
    for case in questions:
        retrieved = knowledge_base.search(case["question"], top_k=args.top_k)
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

    passed_count = sum(1 for result in results if result["passed"])
    output = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "top_k": args.top_k,
        "total": len(results),
        "passed": passed_count,
        "failed": len(results) - passed_count,
        "pass_rate": round(passed_count / len(results), 4) if results else 0.0,
        "results": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(output, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


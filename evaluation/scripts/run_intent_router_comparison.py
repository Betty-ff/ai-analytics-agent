"""Compare deterministic and LLM knowledge-intent routing."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.agent import classify_knowledge_intent
from app.sql_rag.ollama_model import create_ollama_model_callable
from app.sql_rag.semantic_intent import (
    classify_semantic_intent,
    select_hybrid_intent,
)


DEFAULT_QUESTION_FILES = (
    ROOT / "evaluation" / "questions" / "rag_holdout_questions.json",
    ROOT / "evaluation" / "questions" / "rag_confirmation_questions.json",
)


def resolve_question_files(
    question_files: list[Path] | None,
) -> list[Path]:
    if question_files:
        return list(question_files)
    return list(DEFAULT_QUESTION_FILES)


def expected_intent(case: dict[str, Any]) -> str:
    explicit = str(case.get("expected_intent", "")).strip()
    if explicit:
        return explicit
    source = str(case.get("expected_source", ""))
    if source == "data_limitations":
        return "data_limitation"
    if source == "schema_card":
        return "schema_constraint"
    return "none"


def route_for_intent(intent: str) -> str:
    return (
        "knowledge_prefetch"
        if intent
        in {
            "data_limitation",
            "schema_constraint",
            "metric_definition",
        }
        else "agent_tool_choice"
    )


def route_matches(expected_route: str, intent: str) -> bool:
    actual_route = route_for_intent(intent)
    if expected_route == "knowledge_prefetch":
        return actual_route == "knowledge_prefetch"
    return actual_route != "knowledge_prefetch"


def summarize(
    results: list[dict[str, Any]],
    prefix: str,
) -> dict[str, Any]:
    latencies = [result[f"{prefix}_latency_ms"] for result in results]
    return {
        "intent_correct": sum(
            1 for result in results if result[f"{prefix}_intent_correct"]
        ),
        "route_correct": sum(
            1 for result in results if result[f"{prefix}_route_correct"]
        ),
        "intent_accuracy": round(
            sum(
                1
                for result in results
                if result[f"{prefix}_intent_correct"]
            )
            / len(results),
            4,
        )
        if results
        else 0.0,
        "route_accuracy": round(
            sum(
                1
                for result in results
                if result[f"{prefix}_route_correct"]
            )
            / len(results),
            4,
        )
        if results
        else 0.0,
        "latency_ms_avg": round(statistics.mean(latencies), 3),
        "latency_ms_median": round(statistics.median(latencies), 3),
        "latency_ms_max": round(max(latencies), 3),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compare manual and LLM intent routing"
    )
    parser.add_argument(
        "--questions",
        type=Path,
        action="append",
        default=None,
        help="Question JSON files; may be specified multiple times",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "evaluation" / "results" / "intent_router_comparison.json",
    )
    args = parser.parse_args()

    question_files = resolve_question_files(args.questions)
    cases: list[dict[str, Any]] = []
    for path in question_files:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        for case in loaded:
            case["dataset"] = path.stem
            cases.append(case)

    semantic_model = create_ollama_model_callable(
        temperature=0.0,
        num_predict=32,
    )
    results = []
    for case in cases:
        wanted_intent = expected_intent(case)
        expected_route = str(case.get("expected_route", ""))

        started = time.perf_counter()
        manual_intent = classify_knowledge_intent(case["question"])
        manual_latency_ms = (time.perf_counter() - started) * 1000

        started = time.perf_counter()
        semantic_intent = classify_semantic_intent(
            case["question"],
            semantic_model,
        )
        semantic_latency_ms = (time.perf_counter() - started) * 1000
        hybrid = select_hybrid_intent(manual_intent, semantic_intent)
        hybrid_latency_ms = manual_latency_ms + (
            semantic_latency_ms if hybrid.semantic_invoked else 0.0
        )

        results.append(
            {
                "id": case["id"],
                "dataset": case["dataset"],
                "question": case["question"],
                "expected_intent": wanted_intent,
                "expected_route": expected_route,
                "manual_intent": manual_intent,
                "manual_route": route_for_intent(manual_intent),
                "manual_intent_correct": manual_intent == wanted_intent,
                "manual_route_correct": route_matches(
                    expected_route,
                    manual_intent,
                ),
                "manual_latency_ms": round(manual_latency_ms, 3),
                "semantic_intent": semantic_intent,
                "semantic_route": route_for_intent(semantic_intent),
                "semantic_intent_correct": semantic_intent == wanted_intent,
                "semantic_route_correct": route_matches(
                    expected_route,
                    semantic_intent,
                ),
                "semantic_latency_ms": round(semantic_latency_ms, 3),
                "hybrid_intent": hybrid.intent,
                "hybrid_route": route_for_intent(hybrid.intent),
                "hybrid_intent_correct": hybrid.intent == wanted_intent,
                "hybrid_route_correct": route_matches(
                    expected_route,
                    hybrid.intent,
                ),
                "hybrid_semantic_invoked": hybrid.semantic_invoked,
                "hybrid_latency_ms": round(hybrid_latency_ms, 3),
            }
        )

    output = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "total": len(results),
        "question_files": [str(path) for path in question_files],
        "manual": summarize(results, "manual"),
        "semantic": summarize(results, "semantic"),
        "hybrid": summarize(results, "hybrid"),
        "results": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "total": output["total"],
                "manual": output["manual"],
                "semantic": output["semantic"],
                "hybrid": output["hybrid"],
                "output": str(args.output),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Evaluate deterministic metric-definition intent selection."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.agent import classify_knowledge_intent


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


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate metric-definition intent selection"
    )
    parser.add_argument(
        "--questions",
        type=Path,
        default=ROOT
        / "evaluation"
        / "questions" / "metric_definition_confirmation_questions.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT
        / "evaluation"
        / "results" / "metric_definition_confirmation_results.json",
    )
    args = parser.parse_args()

    cases = json.loads(args.questions.read_text(encoding="utf-8"))
    results = []
    for case in cases:
        started = time.perf_counter()
        actual_intent = classify_knowledge_intent(case["question"])
        latency_ms = (time.perf_counter() - started) * 1000
        actual_route = route_for_intent(actual_intent)
        results.append(
            {
                **case,
                "actual_intent": actual_intent,
                "actual_route": actual_route,
                "intent_correct": (
                    actual_intent == case["expected_intent"]
                ),
                "route_correct": (
                    actual_route == case["expected_route"]
                ),
                "latency_ms": round(latency_ms, 4),
            }
        )

    intent_passed = sum(
        1 for result in results if result["intent_correct"]
    )
    route_passed = sum(
        1 for result in results if result["route_correct"]
    )
    output = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "total": len(results),
        "intent_passed": intent_passed,
        "route_passed": route_passed,
        "intent_accuracy": round(intent_passed / len(results), 4)
        if results
        else 0.0,
        "route_accuracy": round(route_passed / len(results), 4)
        if results
        else 0.0,
        "results": results,
    }
    args.output.write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "total": output["total"],
                "intent_passed": output["intent_passed"],
                "route_passed": output["route_passed"],
                "output": str(args.output),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

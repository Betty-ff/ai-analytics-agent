"""Evaluate LLM-first KnowledgePlan routing on known development gaps."""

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

from app.sql_rag.knowledge_plan import plan_knowledge_actions
from app.sql_rag.ollama_model import create_ollama_model_callable


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--questions",
        type=Path,
        default=ROOT
        / "evaluation"
        / "questions" / "knowledge_plan_dev_questions.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT
        / "evaluation"
        / "results" / "knowledge_plan_dev_results_2026-11-17.json",
    )
    args = parser.parse_args()

    from app.core.agent import classify_knowledge_intent

    cases = json.loads(args.questions.read_text(encoding="utf-8"))
    model = create_ollama_model_callable(
        temperature=0.0,
        num_predict=256,
    )
    results: list[dict[str, Any]] = []
    for case in cases:
        plan = plan_knowledge_actions(
            case["question"],
            model=model,
            fallback_classifier=classify_knowledge_intent,
        )
        passed = (
            plan.use_knowledge
            == bool(case.get("expected_use_knowledge"))
        )
        results.append(
            {
                **case,
                "passed": passed,
                "failure_category": (
                    None if passed else "tool_not_called"
                ),
                "plan": plan.to_dict(),
            }
        )

    output = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "router": "qwen2.5:7b",
        "total": len(results),
        "passed": sum(result["passed"] for result in results),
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
                "passed": output["passed"],
                "total": output["total"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

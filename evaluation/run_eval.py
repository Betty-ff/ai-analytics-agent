"""Run the small Text-to-SQL baseline evaluation against the local model."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sql_rag.evaluation import run_evaluation
from sql_rag.ollama_model import create_ollama_model_callable


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Text-to-SQL evaluation")
    parser.add_argument(
        "--questions",
        type=Path,
        default=ROOT / "evaluation" / "questions.json",
    )
    parser.add_argument(
        "--schema",
        type=Path,
        default=ROOT / "knowledge" / "schema_card.md",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=Path(
            r"E:\dataManagement\dataManagement\02-实习任务"
            r"\任务01-SQL取数与电商指标体系\ecommerce.db"
        ),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "evaluation" / "baseline_results.json",
    )
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--max-rows", type=int, default=100)
    args = parser.parse_args()

    cases = json.loads(args.questions.read_text(encoding="utf-8"))
    if args.limit is not None:
        cases = cases[: args.limit]

    schema_card = args.schema.read_text(encoding="utf-8")
    model = create_ollama_model_callable(temperature=0.0, num_predict=512)
    result = run_evaluation(
        cases,
        schema_card,
        args.db,
        model,
        max_rows=args.max_rows,
        timeout_seconds=30.0,
    )

    output = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "model": "qwen2.5:7b",
        "database": str(args.db),
        "schema_file": str(args.schema),
        **result,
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
                "passed": output["passed"],
                "failed": output["failed"],
                "pass_rate": output["pass_rate"],
                "output": str(args.output),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


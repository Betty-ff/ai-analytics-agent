"""Run the small Text-to-SQL baseline evaluation against the local model."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.sql_rag.evaluation import run_evaluation
from app.sql_rag.metric_router import run_metric_question_with_router
from app.sql_rag.metrics import run_metric_question
from app.sql_rag.ollama_model import create_ollama_model_callable
from app.sql_rag.two_stage import run_text_to_sql_two_stage

from app import config


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Text-to-SQL evaluation")
    parser.add_argument(
        "--questions",
        type=Path,
        default=ROOT / "evaluation" / "questions" / "questions.json",
    )
    parser.add_argument(
        "--schema",
        type=Path,
        default=ROOT / "knowledge" / "builtin" / "schema_card.md",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=Path(
            r"E:\dataManagement\workspaces\task01-sql-ecommerce"
            r"\ecommerce.db"
        ),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "evaluation" / "results" / "baseline_results.json",
    )
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--max-rows", type=int, default=100)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--two-stage", action="store_true")
    mode.add_argument("--metric-layer", action="store_true")
    mode.add_argument("--metric-router", action="store_true")
    parser.add_argument(
        "--metrics",
        type=Path,
        default=ROOT / "knowledge" / "builtin" / "metrics.json",
    )
    args = parser.parse_args()

    cases = json.loads(args.questions.read_text(encoding="utf-8"))
    if args.limit is not None:
        cases = cases[: args.limit]

    schema_card = args.schema.read_text(encoding="utf-8")
    model = create_ollama_model_callable(temperature=0.0, num_predict=512)
    query_runner = None
    if args.metric_layer or args.metric_router:
        metrics = json.loads(args.metrics.read_text(encoding="utf-8"))

        def query_runner(question, _schema_card, db_path, _model_callable):
            if args.metric_router:
                return run_metric_question_with_router(
                    question,
                    metrics,
                    db_path,
                    model,
                    max_rows=args.max_rows,
                    timeout_seconds=30.0,
                )
            return run_metric_question(
                question,
                metrics,
                db_path,
                max_rows=args.max_rows,
                timeout_seconds=30.0,
            )
    elif args.two_stage:
        schema_context = json.loads(schema_card)

        def query_runner(question, _schema_card, db_path, model_callable):
            return run_text_to_sql_two_stage(
                question,
                schema_context,
                db_path,
                model_callable,
                max_rows=args.max_rows,
                timeout_seconds=30.0,
            )

    result = run_evaluation(
        cases,
        schema_card,
        args.db,
        model,
        max_rows=args.max_rows,
        timeout_seconds=30.0,
        query_runner=query_runner,
    )

    output = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "model": f"{config.LLM_PROVIDER}:{config.LLM_MODEL}",
        "mode": (
            "metric_router"
            if args.metric_router
            else "metric_layer"
            if args.metric_layer
            else "two_stage"
            if args.two_stage
            else "single_stage"
        ),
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


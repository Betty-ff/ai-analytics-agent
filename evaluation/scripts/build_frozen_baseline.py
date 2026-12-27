"""Build the Step 9 frozen RAG baseline from recorded evaluation files."""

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

from app.sql_rag.evaluation import classify_failure_category


DEFAULT_SOURCES = {
    "retrieval": {
        "original": (
            "rag_section_retrieval_step8_k24_2026-11-06.json",
            "original",
        ),
        "fourth": (
            "rag_section_retrieval_step8_k24_2026-11-06.json",
            "fourth",
        ),
        "fifth": (
            "rag_section_retrieval_step8_k24_2026-11-06.json",
            "fifth",
        ),
        "sixth_normal": (
            "rag_section_retrieval_step8_k24_2026-11-06.json",
            "sixth_normal",
        ),
    },
    "evidence": {
        "original": "rag_original_evidence_step8_2026-11-06.json",
        "fourth": "rag_fourth_evidence_step8_2026-11-06.json",
        "fifth": "rag_fifth_evidence_step8_2026-11-06.json",
        "sixth": "rag_sixth_evidence_step8_2026-11-06.json",
        "challenge": "rag_evidence_challenge_step8_2026-11-06.json",
    },
    "agent": {
        "original": "rag_original_agent_step8_2026-11-06.json",
        "fourth": "rag_fourth_agent_step8_2026-11-06.json",
        "fifth": "rag_fifth_agent_step8_2026-11-06.json",
        "sixth_normal": "rag_sixth_agent_manual_2026-11-06.json",
    },
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT
        / "evaluation"
        / "results" / "rag_frozen_baseline_step9_2026-11-17.json",
    )
    parser.add_argument("--unit-tests", default="pending")
    args = parser.parse_args()

    baseline: dict[str, Any] = {
        "step": 9,
        "name": "RAG rules frozen baseline",
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "unit_tests": args.unit_tests,
        "legacy_section_rules": {
            "status": "legacy",
            "enabled_by_default": False,
            "new_query_rules_allowed": False,
        },
        "datasets": {},
    }
    for group, sources in DEFAULT_SOURCES.items():
        baseline["datasets"][group] = {}
        for name, source in sources.items():
            filename, dataset_name = (
                source if isinstance(source, tuple) else (source, None)
            )
            payload = _load(ROOT / "evaluation" / "results" / filename)
            if "datasets" in payload:
                dataset = payload["datasets"][dataset_name]
                passed = dataset["metadata_passed"]
                total = dataset["total"]
                results = dataset["results"]
            else:
                passed = int(payload.get("passed", 0))
                total = int(payload.get("total", 0))
                results = payload.get("results", [])
            baseline["datasets"][group][name] = {
                "source_file": filename,
                "passed": passed,
                "total": total,
                "failure_categories": _failure_counts(results),
            }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(baseline, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(_summary(baseline), ensure_ascii=False))
    return 0


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _failure_counts(results: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for result in results:
        passed = (
            result.get("metadata_hit")
            if "metadata_hit" in result
            else result.get("passed")
        )
        if passed:
            continue
        normalized = dict(result)
        normalized.setdefault(
            "evidence_status",
            str(
                normalized.get("actual_status")
                or normalized.get("status")
                or "ok"
            ),
        )
        category = (
            normalized.get("failure_category")
            or classify_failure_category(normalized)
            or "unknown"
        )
        counts[category] = counts.get(category, 0) + 1
    return counts


def _summary(baseline: dict[str, Any]) -> dict[str, Any]:
    return {
        group: {
            name: f"{dataset['passed']}/{dataset['total']}"
            for name, dataset in datasets.items()
        }
        for group, datasets in baseline["datasets"].items()
    }


if __name__ == "__main__":
    raise SystemExit(main())

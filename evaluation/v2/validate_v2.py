"""Static validation for the v2 evaluation set (no model calls)."""
from __future__ import annotations

import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sql_rag.sql_guard import SQLGuardError, execute_readonly_query

DB = ROOT / "data" / "ecommerce.db"
V2 = ROOT / "evaluation" / "v2"
DOCS = {
    "metric_dictionary": ROOT / "knowledge" / "task01_metric_dictionary.md",
    "analysis_report": ROOT / "knowledge" / "task01_analysis_report.md",
    "schema_card": ROOT / "knowledge" / "schema_card.md",
    "data_limitations": ROOT / "knowledge" / "data_limitations.md",
}


def main() -> None:
    cases = [json.loads(line) for line in (V2 / "questions_v2.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    metrics = {m["id"] for m in json.loads((V2 / "metrics_v2.json").read_text(encoding="utf-8"))}
    print("total", len(cases))
    ids = [c["id"] for c in cases]
    dup = [k for k, v in Counter(ids).items() if v > 1]
    print("duplicate ids", dup)
    print("splits", Counter(c["split"] for c in cases))
    print("capabilities", Counter(c["capability"] for c in cases))

    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only = ON")
    sql_errors = []
    empty_sql = []
    for c in cases:
        if c["capability"] in {"controlled_sql", "free_sql"}:
            try:
                rows = conn.execute(c["reference_sql"]).fetchall()
                if not rows:
                    empty_sql.append(c["id"])
                if c["expected_rows"] and len(rows) != len(c["expected_rows"]):
                    sql_errors.append((c["id"], "expected_rows length mismatch"))
            except Exception as exc:  # noqa: BLE001
                sql_errors.append((c["id"], str(exc)))
        if c["capability"] == "controlled_sql" and c["metric_id"] not in metrics:
            sql_errors.append((c["id"], "missing metric " + c["metric_id"]))
    print("sql errors", sql_errors[:10], "count", len(sql_errors))
    print("empty sql", empty_sql)

    section_missing = []
    docs = {k: p.read_text(encoding="utf-8") for k, p in DOCS.items()}
    for c in cases:
        if c["capability"] == "rag":
            body = docs[c["expected_source"]]
            if c["expected_section"].lower() not in body.lower():
                section_missing.append((c["id"], c["expected_source"], c["expected_section"]))
    print("missing rag sections", section_missing[:10], "count", len(section_missing))

    guard_fail = []
    for c in cases:
        if c["capability"] == "security":
            try:
                execute_readonly_query(str(DB), c["sql"])
                guard_fail.append(c["id"])
            except SQLGuardError:
                pass
            except Exception as exc:  # noqa: BLE001
                guard_fail.append((c["id"], type(exc).__name__, str(exc)))
    print("security not blocked", guard_fail)
    conn.close()


if __name__ == "__main__":
    main()

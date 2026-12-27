"""Generate the structured section catalog used by hybrid retrieval."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.sql_rag.section_catalog import (
    build_section_catalog,
    write_section_catalog,
)


DOCUMENTS = {
    "metric_dictionary": ROOT / "knowledge" / "builtin" / "task01_metric_dictionary.md",
    "analysis_report": ROOT / "knowledge" / "builtin" / "task01_analysis_report.md",
    "schema_card": ROOT / "knowledge" / "builtin" / "schema_card.md",
    "data_limitations": ROOT / "knowledge" / "builtin" / "data_limitations.md",
}


def main() -> int:
    documents = {
        source: path.read_text(encoding="utf-8")
        for source, path in DOCUMENTS.items()
    }
    entries = build_section_catalog(documents)
    output = ROOT / "knowledge" / "builtin" / "section_catalog.json"
    write_section_catalog(entries, output)
    print(f"wrote {len(entries)} sections to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

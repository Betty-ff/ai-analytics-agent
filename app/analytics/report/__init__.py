# -*- coding: utf-8 -*-
"""报告子包门面：统一导出全部公开与兼容符号。"""
from app.analytics.report.collector import REPORT_SECTIONS, ReportDataCollector
from app.analytics.report.exporters import (
    _extract_section,
    _markdown_to_html,
    _strip_markdown,
    generate_html_report,
    generate_markdown_report,
)
from app.analytics.report.narrative import (
    _CHART_MARKER_RE_PATTERN,
    _build_chart_specs,
    _fallback_narrative,
    _find_insertion_index,
    _weave_charts_into_narrative,
    generate_narrative,
)
from app.analytics.report.orchestrator import generate_full_report
from app.analytics.report.pdf_renderer import (
    CHINESE_FONT_CACHE,
    CHINESE_FONT_PATHS,
    PDFReportGenerator,
    _find_chinese_font,
    _find_serif_font,
)

__all__ = [
    "REPORT_SECTIONS",
    "CHINESE_FONT_PATHS",
    "CHINESE_FONT_CACHE",
    "_find_chinese_font",
    "_find_serif_font",
    "ReportDataCollector",
    "generate_narrative",
    "_CHART_MARKER_RE_PATTERN",
    "_build_chart_specs",
    "_find_insertion_index",
    "_weave_charts_into_narrative",
    "_fallback_narrative",
    "PDFReportGenerator",
    "_strip_markdown",
    "_extract_section",
    "generate_markdown_report",
    "generate_html_report",
    "_markdown_to_html",
    "generate_full_report",
]

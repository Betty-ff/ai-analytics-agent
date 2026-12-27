# -*- coding: utf-8 -*-
"""完整分析报告编排入口（采集 -> 图表 -> 叙事 -> PDF/MD/HTML）。"""
from __future__ import annotations

import os
from typing import Optional

from app.analytics.visualization_module import export_all_charts_as_png, generate_all_charts
from app.analytics.report.collector import REPORT_SECTIONS, ReportDataCollector
from app.analytics.report.exporters import generate_html_report, generate_markdown_report
from app.analytics.report.narrative import _fallback_narrative, generate_narrative
from app.analytics.report.pdf_renderer import PDFReportGenerator

def generate_full_report(
    data_dir: str = None,
    output_dir: str = None,
    sections: list = None,
    use_llm: bool = True,
    progress_callback=None,
    db_path: str = None,
) -> dict:
    """
    一站式生成完整报告

    Args:
        data_dir: 数据目录
        output_dir: 输出目录
        sections: 选中的章节列表，默认全部
        use_llm: 是否使用 LLM 生成叙事
        progress_callback: 进度回调 (msg: str) -> None
        db_path: 可选，显式指定业务数据库路径（多租户隔离）

    Returns:
        dict: {
            "pdf_path": str,
            "markdown": str,
            "html": str,
            "data_summary": dict,
            "narrative": str,
            "png_paths": dict,
        }
    """
    explicit_output_dir = output_dir is not None
    if output_dir is None:
        import tempfile
        from app import config
        os.makedirs(config.STORAGE_LOGS_DIR, exist_ok=True)
        output_dir = tempfile.mkdtemp(prefix="report_", dir=config.STORAGE_LOGS_DIR)

    os.makedirs(output_dir, exist_ok=True)

    def log(msg):
        print(msg)
        if progress_callback:
            progress_callback(msg)

    if sections is None:
        sections = [s["key"] for s in REPORT_SECTIONS if s["default"]]

    # 1. 采集数据
    try:
        log("📊 采集分析数据...")
        collector = ReportDataCollector(data_dir, db_path=db_path)
        data_summary = collector.get_summary()
    except Exception:
        if explicit_output_dir and os.path.isdir(output_dir):
            import shutil
            shutil.rmtree(output_dir, ignore_errors=True)
        raise

    if collector.has_data:
        log(f"  ✅ {data_summary.get('total_rows', 0):,} 行数据已加载")

    # 2. 生成图表 PNG
    log("📈 生成可视化图表 PNG...")
    try:
        png_paths = export_all_charts_as_png(data_dir=data_dir, output_dir=output_dir, db_path=db_path)
        log(f"  ✅ {len(png_paths)} 张图表已导出")
    except Exception as e:
        log(f"  ⚠️ 图表导出失败: {e}")
        png_paths = {}

    # 3. LLM 叙事
    if use_llm:
        log("🤖 调用 LLM 生成叙事文本...")
        try:
            narrative = generate_narrative(data_summary, section="all")
            log(f"  ✅ 叙事文本已生成 ({len(narrative)} 字符)")
        except Exception as e:
            log(f"  ⚠️ LLM 调用失败: {e}，使用备用模板")
            narrative = _fallback_narrative(data_summary, "all", selected_sections=sections)
    else:
        log("📝 使用备用模板生成叙事...")
        narrative = _fallback_narrative(data_summary, "all", selected_sections=sections)

    # 4. 生成 PDF
    log("📄 生成 PDF 报告...")
    pdf_path = os.path.join(output_dir, "analysis_report.pdf")
    try:
        pdf_gen = PDFReportGenerator()
        pdf_gen.generate(pdf_path, narrative, png_paths, data_summary, sections)
        log(f"  ✅ PDF 已保存: {pdf_path}")
    except Exception as e:
        log(f"  ❌ PDF 生成失败: {e}")
        import traceback
        log(traceback.format_exc())
        pdf_path = None

    # 5. 生成 Markdown
    log("📝 生成 Markdown 报告...")
    md_text = generate_markdown_report(narrative, data_summary, sections, png_paths=png_paths)
    md_path = os.path.join(output_dir, "analysis_report.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md_text)
    log(f"  ✅ Markdown 已保存: {md_path}")

    # 6. 生成 HTML
    log("🌐 生成 HTML 报告...")
    html_text = generate_html_report(narrative, png_paths, data_summary, sections,
                                     chart_html_dir=output_dir)
    html_path = os.path.join(output_dir, "analysis_report.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html_text)
    log(f"  ✅ HTML 已保存: {html_path}")

    log("\n🎉 报告生成完成！")

    return {
        "pdf_path": pdf_path,
        "markdown": md_text,
        "markdown_path": md_path,
        "html": html_text,
        "html_path": html_path,
        "data_summary": data_summary,
        "narrative": narrative,
        "png_paths": png_paths,
        "output_dir": output_dir,
    }

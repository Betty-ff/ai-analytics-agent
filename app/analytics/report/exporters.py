# -*- coding: utf-8 -*-
"""报告 Markdown 与 HTML 导出器。"""
from __future__ import annotations

import base64
import html as html_lib
import os
import re
from datetime import datetime
from typing import Optional

from app.analytics.visualization_module import overview_cards_html
from app.analytics.report.narrative import (
    _CHART_MARKER_RE_PATTERN,
    _build_chart_specs,
    _weave_charts_into_narrative,
)

def _strip_markdown(text: str) -> str:
    """去除行内 Markdown 标记，保留纯文本"""
    import re as _re
    text = _re.sub(r'\*\*(.+?)\*\*', r'\1', text)   # 加粗
    text = _re.sub(r'`([^`]+)`', r'\1', text)        # 行内代码
    text = _re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)  # 链接
    text = text.lstrip("#-*> ").strip()
    return text


def _extract_section(narrative: str, markers: list) -> str:
    """从叙事文本中提取指定章节"""
    lines = narrative.split("\n")
    start_idx = None
    end_idx = None

    for i, line in enumerate(lines):
        if start_idx is None:
            for marker in markers[:1]:
                if marker in line:
                    start_idx = i
                    break
        elif start_idx is not None:
            for marker in markers[1:]:
                if marker in line and i > start_idx + 1:
                    end_idx = i
                    break
            if end_idx:
                break
            # 检测到下一个 ## 标题
            if line.strip().startswith("## ") and i > start_idx + 1:
                end_idx = i
                break

    if start_idx is not None:
        end_idx = end_idx or len(lines)
        return "\n".join(lines[start_idx:end_idx]).strip()
    return ""


# ═══════════════════════════════════════════════════════════
# Markdown 报告生成
# ═══════════════════════════════════════════════════════════

def generate_markdown_report(
    narrative: str,
    data_summary: dict,
    selected_sections: list = None,
    title: str = "电商数据分析报告",
    png_paths: dict = None,
) -> str:
    """
    生成 Markdown 格式报告（图文就近穿插，含图前引导、图卡定位说明与图后解读）

    Returns:
        Markdown 字符串
    """
    import re

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    available = (
        {k for k, p in (png_paths or {}).items() if p and os.path.exists(p)}
        if png_paths is not None
        else {"sales_trend", "rfm_scatter", "category_pie", "region_bar", "return_rate", "profit", "feature_importance"}
    )
    woven_narrative, chart_specs, figure_numbers = _weave_charts_into_narrative(
        narrative, available, data_summary, selected_sections=selected_sections
    )

    marker_re = re.compile(_CHART_MARKER_RE_PATTERN)
    rendered_narrative_lines = []
    for line in woven_narrative.split("\n"):
        m = marker_re.match(line.strip())
        if m:
            ck = m.group(1)
            spec = chart_specs.get(ck, {})
            fig_no = figure_numbers.get(ck, "")
            fig_title = f"图 {fig_no}：{spec.get('title', ck)}" if fig_no else spec.get("title", ck)
            img_name = os.path.basename(png_paths[ck]) if (png_paths and ck in png_paths) else f"{ck}.png"
            rendered_narrative_lines.extend([
                f"![{fig_title}]({img_name})",
                f"*{fig_title} ｜ 说明问题：{spec.get('purpose', '')} ｜ 支撑结论：{spec.get('supports', '')} ｜ 置图依据：{spec.get('placement_reason', '')}*",
            ])
        else:
            rendered_narrative_lines.append(line)

    lines = [
        f"# {title}",
        "",
        f"> 由数据分析平台自动生成 | {now}",
        "",
        "---",
        "",
    ]

    # 数据摘要表格
    lines.append("## 关键指标速览\n")
    lines.append("| 指标 | 值 |")
    lines.append("|------|-----|")
    lines.append(f"| 数据规模 | {data_summary.get('total_rows', 'N/A'):,} 行（有效订单 {data_summary.get('valid_rows', 0):,} 笔） |")
    lines.append(f"| 总销售额 | ¥{data_summary.get('total_sales', 0):,.0f} |")
    lines.append(f"| 日期范围 | {data_summary.get('date_range', 'N/A')} |")
    if data_summary.get("total_profit"):
        lines.append(f"| 总利润 | ¥{data_summary.get('total_profit', 0):,.0f} |")
    rr_val = data_summary.get("overall_return_rate_pct", data_summary.get("overall_return_rate"))
    if rr_val is not None:
        lines.append(f"| 整体退货率 | {rr_val:.1f}% |")
    lines.append("")
    lines.append("---\n")

    lines.append("\n".join(rendered_narrative_lines))
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("*本报告由数据分析平台自动生成，关键经营指标请以原始口径为准。*")

    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════
# HTML 报告生成（预览用，图文协同编排）
# ═══════════════════════════════════════════════════════════

def generate_html_report(
    narrative: str,
    png_paths: dict,
    data_summary: dict,
    selected_sections: list = None,
    title: str = "电商数据分析报告",
    embed_images: bool = True,
    chart_html_dir: str = None,
) -> str:
    """
    生成 HTML 格式报告（图表按论点嵌入对应章节正文，无文末图表堆砌）

    Returns:
        HTML 字符串
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    png_paths = png_paths or {}

    # 图表 base64 编码 + HTML 备用图检测
    chart_embeds = {}
    chart_fallbacks = {}
    all_chart_keys = (
        "sales_trend", "rfm_scatter", "category_pie", "region_bar",
        "return_rate", "profit", "feature_importance",
    )
    for key in all_chart_keys:
        path = png_paths.get(key)
        if embed_images and path and os.path.exists(path):
            with open(path, "rb") as f:
                chart_embeds[key] = base64.b64encode(f.read()).decode("utf-8")
            continue
        fallback_file = os.path.join(chart_html_dir, f"{key}.html") if chart_html_dir else None
        if fallback_file and os.path.exists(fallback_file):
            with open(fallback_file, "r", encoding="utf-8") as f:
                chart_fallbacks[key] = f.read()

    available_charts = set(chart_embeds.keys()) | set(chart_fallbacks.keys())

    # 将可用图表按论证逻辑编排到对应章节与论点附近
    woven_narrative, chart_specs, figure_numbers = _weave_charts_into_narrative(
        narrative, available_charts, data_summary, selected_sections=selected_sections
    )

    def _render_inline_chart_html(chart_key: str) -> str:
        spec = chart_specs.get(chart_key, {})
        fig_no = figure_numbers.get(chart_key, "")
        fig_title = spec.get("title", chart_key)
        badge_text = f"图 {fig_no}" if fig_no else "图表"

        if chart_key in chart_embeds:
            media_html = (
                f'<img src="data:image/png;base64,{chart_embeds[chart_key]}" '
                f'alt="{html_lib.escape(fig_title)}" />'
            )
        elif chart_key in chart_fallbacks:
            media_html = (
                f'<iframe srcdoc="{html_lib.escape(chart_fallbacks[chart_key], quote=True)}" '
                f'title="{html_lib.escape(fig_title)}" loading="lazy" class="rpt-iframe"></iframe>'
            )
        else:
            return ""

        purpose = html_lib.escape(spec.get("purpose", ""))
        supports = html_lib.escape(spec.get("supports", ""))
        reason = html_lib.escape(spec.get("placement_reason", ""))
        return f"""
        <figure class="rpt-figure rpt-inline-figure" data-chart-key="{html_lib.escape(chart_key)}">
            <div class="rpt-fig-head">
                <span class="rpt-fig-badge">{html_lib.escape(badge_text)}</span>
                <span class="rpt-fig-title">{html_lib.escape(fig_title)}</span>
            </div>
            <div class="rpt-fig-media">{media_html}</div>
            <figcaption class="rpt-fig-meta">
                <div><strong>说明问题：</strong>{purpose}</div>
                <div><strong>支撑结论：</strong>{supports}</div>
                <div><strong>编排依据：</strong>{reason}</div>
            </figcaption>
        </figure>"""

    # 将编排后的 Markdown 叙事转为结构化 HTML，并提取目录项（无孤立的「可视化图表」文末项）
    toc_items = []
    narrative_html = _markdown_to_html(
        woven_narrative,
        toc_items=toc_items,
        chart_renderer=_render_inline_chart_html,
    )

    # 目录导航 HTML（桌面吸顶横条，移动端可展开/收起）
    toc_links_html = "".join(
        f'<a href="#{html_lib.escape(sec_id)}" class="rpt-toc-link{" is-active" if idx == 0 else ""}" '
        f'data-toc-target="{html_lib.escape(sec_id)}">{html_lib.escape(sec_title)}</a>'
        for idx, (sec_id, sec_title) in enumerate(toc_items)
    )
    toc_html = (
        f"""
<nav class="rpt-toc" aria-label="报告章节目录">
    <button type="button" class="rpt-toc-toggle" data-rpt-toc-toggle aria-expanded="false">
        <span class="rpt-toc-label">报告目录（{len(toc_items)} 节）</span>
        <span class="rpt-toc-caret" aria-hidden="true">▾</span>
    </button>
    <div class="rpt-toc-list">{toc_links_html}</div>
</nav>"""
        if toc_items
        else ""
    )

    # 数据摘要卡片（克制商务风格，保持数据完整）
    cards_html = ""
    items = [
        ("数据规模", f"{data_summary.get('total_rows', 'N/A'):,} 行", False, False),
        ("总销售额", f"¥{data_summary.get('total_sales', 0):,.0f}", True, False),
        ("日期范围", str(data_summary.get('date_range', 'N/A')), False, True),
    ]
    if data_summary.get("overall_return_rate") is not None:
        items.append(("整体退货率", f"{data_summary['overall_return_rate']:.1f}%", False, False))
    elif data_summary.get("overall_return_rate_pct") is not None:
        items.append(("整体退货率", f"{data_summary['overall_return_rate_pct']:.1f}%", False, False))
    if data_summary.get("total_profit"):
        items.append(("总利润", f"¥{data_summary.get('total_profit', 0):,.0f}", True, False))

    for label, value, accent, is_date in items:
        cls = "rpt-kpi"
        if accent:
            cls += " is-accent"
        if is_date:
            cls += " is-date"
        cards_html += f"""
        <div class="{cls}">
            <div class="rpt-kpi-label">{html_lib.escape(label)}</div>
            <div class="rpt-kpi-val" title="{html_lib.escape(value)}">{html_lib.escape(value)}</div>
        </div>"""

    html = f"""<style>
    .report-wrapper {{
        font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif;
        width: 100%;
        max-width: 100%;
        margin: 0 auto;
        padding: 0 0 28px;
        background: #ffffff;
        color: #0f172a;
        line-height: 1.75;
        font-size: 14px;
        box-sizing: border-box;
    }}
    .report-wrapper *, .report-wrapper *::before, .report-wrapper *::after {{
        box-sizing: border-box;
    }}
    .report-wrapper .rpt-toc {{
        position: sticky;
        top: 0;
        z-index: 10;
        background: #ffffff;
        border-bottom: 1px solid #e5e7eb;
        padding: 10px 24px;
    }}
    .report-wrapper .rpt-toc-toggle {{
        display: none;
        width: 100%;
        align-items: center;
        justify-content: space-between;
        padding: 7px 10px;
        border: 1px solid #e5e7eb;
        border-radius: 8px;
        background: #f9fafb;
        color: #0f172a;
        font-size: 12.5px;
        font-weight: 600;
        cursor: pointer;
    }}
    .report-wrapper .rpt-toc-caret {{
        transition: transform 150ms cubic-bezier(0.22, 1, 0.36, 1);
    }}
    .report-wrapper .rpt-toc.is-open .rpt-toc-caret {{
        transform: rotate(180deg);
    }}
    .report-wrapper .rpt-toc-list {{
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 6px;
        width: 100%;
    }}
    .report-wrapper a.rpt-toc-link {{
        display: inline-flex;
        align-items: center;
        padding: 4px 10px;
        border-radius: 6px;
        font-size: 12px;
        font-weight: 500;
        color: #475569 !important;
        text-decoration: none !important;
        border: 1px solid transparent;
        transition: background 150ms ease, color 150ms ease, border-color 150ms ease;
    }}
    .report-wrapper a.rpt-toc-link:hover {{
        background: #f1f5f9;
        color: #0f172a !important;
        text-decoration: none !important;
    }}
    .report-wrapper a.rpt-toc-link.is-active {{
        background: #eff6ff;
        color: #1d4ed8 !important;
        border-color: #bfdbfe;
        font-weight: 600;
        text-decoration: none !important;
    }}
    .report-wrapper .rpt-body {{
        padding: 24px 28px 8px;
    }}
    .report-wrapper .rpt-header {{
        padding-bottom: 18px;
        margin-bottom: 20px;
        border-bottom: 1px solid #e5e7eb;
    }}
    .report-wrapper .rpt-eyebrow {{
        font-size: 11.5px;
        font-weight: 600;
        color: #1d4ed8;
        letter-spacing: 0.04em;
        margin-bottom: 6px;
    }}
    .report-wrapper .rpt-header h1 {{
        font-size: 22px;
        font-weight: 700;
        letter-spacing: -0.02em;
        margin: 0 0 6px 0;
        color: #0f172a;
        line-height: 1.3;
    }}
    .report-wrapper .rpt-header .meta {{
        font-size: 12px;
        color: #64748b;
        margin: 0;
        font-variant-numeric: tabular-nums;
    }}
    .report-wrapper .rpt-kpis {{
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(135px, 1fr));
        gap: 10px;
        margin-bottom: 24px;
    }}
    .report-wrapper .rpt-kpi {{
        background: #f9fafb;
        border: 1px solid #e5e7eb;
        border-radius: 10px;
        padding: 12px 14px;
        min-width: 0;
    }}
    .report-wrapper .rpt-kpi.is-accent {{
        border-top: 2px solid #1d4ed8;
        background: #ffffff;
    }}
    .report-wrapper .rpt-kpi-label {{
        font-size: 11.5px;
        color: #64748b;
        margin-bottom: 4px;
    }}
    .report-wrapper .rpt-kpi-val {{
        font-size: 16px;
        font-weight: 700;
        color: #0f172a;
        font-variant-numeric: tabular-nums;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }}
    .report-wrapper .rpt-kpi.is-date .rpt-kpi-val {{
        font-size: 13px;
        font-weight: 600;
        white-space: normal;
        line-height: 1.4;
        word-break: break-word;
    }}
    .report-wrapper .rpt-section {{
        margin-bottom: 24px;
    }}
    .report-wrapper h2 {{
        font-size: 17px;
        font-weight: 700;
        color: #0f172a;
        margin: 26px 0 12px;
        padding-bottom: 8px;
        border-bottom: 1px solid #e5e7eb;
        scroll-margin-top: 56px;
        line-height: 1.4;
    }}
    .report-wrapper .rpt-section > h2:first-child {{
        margin-top: 4px;
    }}
    .report-wrapper h3 {{
        font-size: 15px;
        font-weight: 600;
        color: #0f172a;
        margin: 18px 0 8px;
        line-height: 1.45;
    }}
    .report-wrapper h4 {{
        font-size: 14px;
        font-weight: 600;
        color: #334155;
        margin: 14px 0 6px;
    }}
    .report-wrapper p {{
        margin: 0 0 10px;
        color: #334155;
    }}
    .report-wrapper strong {{
        color: #0f172a;
        font-weight: 600;
    }}
    .report-wrapper ul, .report-wrapper ol {{
        margin: 6px 0 12px 20px;
        padding: 0;
        color: #334155;
    }}
    .report-wrapper li {{
        margin: 4px 0;
    }}
    .report-wrapper blockquote {{
        margin: 10px 0 16px;
        padding: 10px 14px;
        border-left: 3px solid #1d4ed8;
        background: #f8fafc;
        border-radius: 0 8px 8px 0;
        color: #334155;
        font-size: 13px;
    }}
    .report-wrapper code {{
        font-family: 'Cascadia Code', ui-monospace, Consolas, monospace;
        font-size: 12px;
        background: #f1f5f9;
        color: #0f172a;
        padding: 1px 5px;
        border-radius: 4px;
    }}
    .report-wrapper pre {{
        margin: 12px 0;
        padding: 12px 14px;
        background: #0f172a;
        color: #e2e8f0;
        border-radius: 8px;
        overflow-x: auto;
        max-width: 100%;
        font-size: 12px;
        line-height: 1.6;
    }}
    .report-wrapper pre code {{
        background: transparent;
        color: inherit;
        padding: 0;
    }}
    .report-wrapper hr {{
        border: 0;
        border-top: 1px solid #e5e7eb;
        margin: 18px 0;
    }}
    .report-wrapper .rpt-table-wrap {{
        width: 100%;
        max-width: 100%;
        overflow-x: auto;
        margin: 12px 0 14px;
        border: 1px solid #e5e7eb;
        border-radius: 8px;
        background: #ffffff;
    }}
    .report-wrapper table {{
        width: 100%;
        border-collapse: collapse;
        font-size: 12.5px;
        margin: 0;
        font-variant-numeric: tabular-nums;
    }}
    .report-wrapper th {{
        background: #f9fafb;
        color: #334155;
        padding: 9px 12px;
        text-align: left;
        font-weight: 600;
        border-bottom: 1px solid #e5e7eb;
        white-space: nowrap;
    }}
    .report-wrapper td {{
        padding: 8px 12px;
        border-bottom: 1px solid #f1f5f9;
        color: #0f172a;
    }}
    .report-wrapper tr:last-child td {{
        border-bottom: 0;
    }}
    .report-wrapper .rpt-figure {{
        margin: 14px 0 12px;
        border: 1px solid #e5e7eb;
        border-radius: 10px;
        background: #ffffff;
        overflow: hidden;
    }}
    .report-wrapper .rpt-fig-head {{
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 8px;
        padding: 10px 14px;
        border-bottom: 1px solid #f1f5f9;
        background: #f9fafb;
    }}
    .report-wrapper .rpt-fig-badge {{
        display: inline-flex;
        align-items: center;
        padding: 1px 8px;
        border-radius: 999px;
        background: #eff6ff;
        border: 1px solid #bfdbfe;
        color: #1d4ed8;
        font-size: 11px;
        font-weight: 700;
        font-variant-numeric: tabular-nums;
    }}
    .report-wrapper .rpt-fig-title {{
        font-size: 13.5px;
        font-weight: 600;
        color: #0f172a;
    }}
    .report-wrapper .rpt-fig-media {{
        padding: 12px 14px 10px;
        background: #ffffff;
    }}
    .report-wrapper img {{
        display: block;
        max-width: 100%;
        height: auto;
        border-radius: 6px;
        margin: 0 auto;
    }}
    .report-wrapper .rpt-iframe {{
        width: 100%;
        height: 440px;
        border: 0;
        border-radius: 6px;
        background: #ffffff;
    }}
    .report-wrapper .rpt-fig-meta {{
        padding: 9px 14px;
        border-top: 1px solid #f1f5f9;
        background: #f8fafc;
        font-size: 12px;
        line-height: 1.65;
        color: #475569;
        display: flex;
        flex-direction: column;
        gap: 2px;
    }}
    .report-wrapper .rpt-fig-meta strong {{
        color: #334155;
        font-weight: 600;
    }}
    .report-wrapper .rpt-footer {{
        text-align: center;
        color: #64748b;
        font-size: 12px;
        margin-top: 24px;
        padding-top: 16px;
        border-top: 1px solid #e5e7eb;
    }}
    @media (max-width: 768px) {{
        .report-wrapper .rpt-toc {{
            padding: 10px 14px;
        }}
        .report-wrapper .rpt-toc-toggle {{
            display: flex;
        }}
        .report-wrapper .rpt-toc-list {{
            display: none;
            flex-direction: column;
            align-items: stretch;
            margin-top: 8px;
            padding-top: 8px;
            border-top: 1px solid #f1f5f9;
        }}
        .report-wrapper .rpt-toc.is-open .rpt-toc-list {{
            display: flex;
        }}
        .report-wrapper .rpt-body {{
            padding: 16px 14px 8px;
        }}
        .report-wrapper .rpt-header h1 {{
            font-size: 19px;
        }}
        .report-wrapper .rpt-kpis {{
            grid-template-columns: repeat(2, minmax(0, 1fr));
        }}
    }}
</style>
<div class="report-wrapper">
{toc_html}
<div class="rpt-body">
    <header class="rpt-header">
        <div class="rpt-eyebrow">电商数据分析报告</div>
        <h1>{html_lib.escape(title)}</h1>
        <p class="meta">生成时间：{html_lib.escape(now)} · 基于当前激活数据集自动汇总 · 图文协同编排</p>
    </header>

    <div class="rpt-kpis">{cards_html}</div>

    <div class="rpt-section">
        {narrative_html}
    </div>

    <div class="rpt-footer">
        <p>本报告由数据分析平台自动生成，关键经营指标请以原始口径为准。</p>
    </div>
</div>
</div>"""

    return html


def _markdown_to_html(md_text: str, toc_items: list = None, chart_renderer=None) -> str:
    """Markdown → HTML 转换 — 支持行内图表占位符/标题锚点/表格滚动容器/代码块/列表/加粗/引用/分隔线"""
    import re

    lines = (md_text or "").split("\n")
    html_lines = []
    in_ul = False
    in_ol = False
    in_table = False
    in_code = False
    code_buf = []
    table_rows = []
    sec_counter = 0
    marker_re = re.compile(_CHART_MARKER_RE_PATTERN)

    def _close_lists():
        nonlocal in_ul, in_ol
        if in_ul:
            html_lines.append("</ul>")
            in_ul = False
        if in_ol:
            html_lines.append("</ol>")
            in_ol = False

    def _close_table():
        nonlocal in_table, table_rows
        if in_table and table_rows:
            html_lines.append('<div class="rpt-table-wrap"><table class="md-table">')
            for ri, row in enumerate(table_rows):
                tag = "th" if ri == 0 else "td"
                html_lines.append("<tr>")
                for cell in row:
                    cell_clean = _format_inline(cell.strip())
                    html_lines.append(f"<{tag}>{cell_clean}</{tag}>")
                html_lines.append("</tr>")
            html_lines.append("</table></div>")
        in_table = False
        table_rows = []

    def _close_code():
        nonlocal in_code, code_buf
        if in_code:
            escaped = html_lib.escape("\n".join(code_buf))
            html_lines.append(f"<pre><code>{escaped}</code></pre>")
        in_code = False
        code_buf = []

    def _format_inline(text: str) -> str:
        """处理行内格式：**加粗**、`代码`"""
        text = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', text)
        text = re.sub(r'`([^`]+)`', r'<code>\1</code>', text)
        return text

    for line in lines:
        stripped = line.strip()

        # 代码块 ```
        if stripped.startswith("```"):
            _close_lists()
            _close_table()
            if in_code:
                _close_code()
            else:
                in_code = True
                code_buf = []
            continue

        if in_code:
            code_buf.append(line)
            continue

        # 空行 → 关闭所有块级元素
        if not stripped:
            _close_lists()
            _close_table()
            continue

        # 行内图表占位符 [[CHART:...]]
        cm = marker_re.match(stripped)
        if cm:
            _close_lists()
            _close_table()
            if callable(chart_renderer):
                rendered = chart_renderer(cm.group(1))
                if rendered:
                    html_lines.append(rendered)
            continue

        # 引用块 >
        if stripped.startswith("> "):
            _close_lists()
            _close_table()
            html_lines.append(f"<blockquote>{_format_inline(stripped[2:])}</blockquote>")
            continue

        # 分隔线 ---
        if stripped == "---" or stripped == "***":
            _close_lists()
            _close_table()
            html_lines.append("<hr>")
            continue

        # 标题
        if stripped.startswith("#### "):
            _close_lists()
            _close_table()
            html_lines.append(f"<h4>{_format_inline(stripped[5:])}</h4>")
            continue
        if stripped.startswith("### "):
            _close_lists()
            _close_table()
            html_lines.append(f"<h3>{_format_inline(stripped[4:])}</h3>")
            continue
        if stripped.startswith("## "):
            _close_lists()
            _close_table()
            sec_counter += 1
            sec_id = f"rpt-sec-{sec_counter}"
            raw_title = stripped[3:].strip()
            if toc_items is not None:
                toc_items.append((sec_id, _strip_markdown(raw_title)))
            html_lines.append(f'<h2 id="{sec_id}">{_format_inline(raw_title)}</h2>')
            continue

        # 表格行
        if "|" in stripped and stripped.startswith("|"):
            _close_lists()
            if re.match(r'^[\|\s\-:]+$', stripped):
                continue
            cells = [c for c in stripped.split("|")]
            if cells and cells[0] == "":
                cells = cells[1:]
            if cells and cells[-1] == "":
                cells = cells[:-1]
            table_rows.append(cells)
            in_table = True
            continue

        # 有序列表 (数字. 开头)
        ol_match = re.match(r'^(\d+)\.\s+(.+)$', stripped)
        if ol_match:
            _close_table()
            if in_ul:
                html_lines.append("</ul>")
                in_ul = False
            if not in_ol:
                html_lines.append("<ol>")
                in_ol = True
            html_lines.append(f"<li>{_format_inline(ol_match.group(2))}</li>")
            continue

        # 无序列表
        if stripped.startswith("- ") or stripped.startswith("* "):
            _close_table()
            if in_ol:
                html_lines.append("</ol>")
                in_ol = False
            if not in_ul:
                html_lines.append("<ul>")
                in_ul = True
            html_lines.append(f"<li>{_format_inline(stripped[2:])}</li>")
            continue

        # 普通段落
        _close_lists()
        _close_table()
        html_lines.append(f"<p>{_format_inline(stripped)}</p>")

    # 收尾
    _close_code()
    _close_lists()
    _close_table()

    return "\n".join(html_lines)

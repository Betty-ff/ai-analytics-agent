# -*- coding: utf-8 -*-
"""报告 PDF 渲染器与跨平台 CJK 字体探测（Windows / Linux Docker 通用）。"""
from __future__ import annotations

import os
import re
from datetime import datetime
from typing import Optional

from app.analytics.report.collector import REPORT_SECTIONS
from app.analytics.report.exporters import _extract_section, _strip_markdown
from app.analytics.report.narrative import (
    _CHART_MARKER_RE_PATTERN,
    _build_chart_specs,
    _weave_charts_into_narrative,
)

CHINESE_FONT_PATHS = [
    # 环境变量显式指定（Docker / Linux 优先）
    os.environ.get("REPORT_FONT_PATH", ""),
    # Linux Noto Sans CJK / WenQuanYi（Docker 镜像预装）
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    # Windows 字体
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/simsun.ttc",
    "C:/Windows/Fonts/simfang.ttf",
    "C:/Windows/Fonts/simkai.ttf",
    "C:/Windows/Fonts/STSONG.TTF",
    "C:/Windows/Fonts/STKAITI.TTF",
]

CHINESE_FONT_CACHE: str | None = None


def _find_chinese_font() -> str | None:
    """跨平台查找可用中文字体（优先 REPORT_FONT_PATH -> Linux Noto/WenQuanYi -> Windows YaHei）。"""
    global CHINESE_FONT_CACHE
    env_font = os.environ.get("REPORT_FONT_PATH", "").strip()
    if env_font and os.path.exists(env_font):
        return env_font
    if CHINESE_FONT_CACHE and os.path.exists(CHINESE_FONT_CACHE):
        return CHINESE_FONT_CACHE
    for path in CHINESE_FONT_PATHS:
        if path and os.path.exists(path):
            CHINESE_FONT_CACHE = path
            return path
    return None


def _find_serif_font() -> str | None:
    """查找衬线中文字体（封面标题用），不可用时回退无衬线中文字体。"""
    serif_paths = [
        os.environ.get("REPORT_SERIF_FONT_PATH", ""),
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSerifCJK-Regular.ttc",
        "C:/Windows/Fonts/simfang.ttf",
        "C:/Windows/Fonts/simkai.ttf",
        "C:/Windows/Fonts/STKAITI.TTF",
    ]
    for path in serif_paths:
        if path and os.path.exists(path):
            return path
    return _find_chinese_font()


_PDF_EMOJI_MAP = {
    "⚠️": "[注意]",
    "⚠": "[注意]",
    "✅": "[完成]",
    "❌": "[异常]",
    "🔴": "[高]",
    "🟡": "[中]",
    "🟢": "[低]",
    "💡": "[建议]",
    "📊": "",
    "📈": "",
    "📉": "",
    "📄": "",
    "📝": "",
    "🌐": "",
    "🎉": "",
    "🤖": "",
    "👥": "",
    "🔍": "",
    "🧹": "",
    "📂": "",
    "🔧": "",
    "⚖": "",
    "ℹ": "",
}
_PDF_NON_BMP_RE = re.compile(r"[\U00010000-\U0010FFFF]")


def _sanitize_pdf_text(text: str) -> str:
    """移除中文字体不支持的 emoji / 变体选择符，避免 PDF 出现方框或 missing glyph 告警。"""
    if not text:
        return ""
    out = str(text)
    for emo, repl in _PDF_EMOJI_MAP.items():
        if emo in out:
            out = out.replace(emo, repl)
    out = out.replace("\ufe0f", "").replace("\ufe0e", "")
    out = _PDF_NON_BMP_RE.sub("", out)
    return out


class PDFReportGenerator:
    """使用 fpdf2 生成 PDF 报告 — 支持中文、正式封面、表格"""

    def __init__(self):
        self.font_path = _find_chinese_font()
        self.serif_path = _find_serif_font()
        self.font_name = "CJK"
        self.font_bold = "CJKB"
        self.font_serif = "CJKS"
        self._fonts_ok = False

    def _setup_fonts(self, pdf):
        """注册中文字体，同时注册常规体和衬线体"""
        if not self.font_path or not os.path.exists(self.font_path):
            return False

        try:
            # 主字体（常规 + 粗体）
            pdf.add_font(self.font_name, "", self.font_path)
            pdf.add_font(self.font_bold, "", self.font_path)  # fpdf2 不支持 style，用不同 family name

            # 衬线字体（封面用）
            if self.serif_path and os.path.exists(self.serif_path) and self.serif_path != self.font_path:
                pdf.add_font(self.font_serif, "", self.serif_path)
            else:
                self.font_serif = self.font_name  # 降级

            self._fonts_ok = True
            return True
        except Exception as e:
            print(f"[PDF] 字体注册失败: {e}")
            self._fonts_ok = False
            return False

    def _ensure_font(self, pdf):
        """确保字体可用，否则抛出清晰错误"""
        if not self._fonts_ok:
            raise RuntimeError(
                "PDF 中文字体加载失败。请确保系统安装了微软雅黑（msyh.ttc）或黑体（simhei.ttf）。\n"
                "字体路径：C:/Windows/Fonts/"
            )

    def _draw_table(self, pdf, headers: list, rows: list, col_widths: list = None, font_size: int = 8):
        """绘制带边框的正式表格"""
        CONTENT_WIDTH = 170
        if col_widths is None:
            # 平均分配
            col_widths = [CONTENT_WIDTH / len(headers)] * len(headers)

        # 表头
        pdf.set_font(self.font_name, "", font_size)
        pdf.set_fill_color(240, 244, 255)  # 浅蓝底
        for i, (header, w) in enumerate(zip(headers, col_widths)):
            header = _sanitize_pdf_text(str(header).replace("**", ""))
            pdf.cell(w, 7, header, border=1, fill=True, align="C")
        pdf.ln()

        # 数据行
        pdf.set_fill_color(255, 255, 255)
        for ri, row in enumerate(rows):
            if ri % 2 == 1:
                pdf.set_fill_color(248, 249, 252)  # 交替灰白行
            else:
                pdf.set_fill_color(255, 255, 255)

            # 计算最大行高
            max_lines = 1
            for i, (cell, w) in enumerate(zip(row, col_widths)):
                text = _sanitize_pdf_text(str(cell) if cell is not None else "")
                text = text.replace("**", "")
                # 估算需要多少行
                char_width = font_size * 0.5  # 中文字符宽度估算
                chars_per_line = max(1, int((w - 2) / char_width))
                lines_needed = max(1, -(-len(text) // chars_per_line))  # ceil division
                max_lines = max(max_lines, lines_needed)

            row_height = max(7, max_lines * 5 + 2)

            # 检查是否需要换页
            if pdf.get_y() + row_height > 270:
                pdf.add_page()

            y_before = pdf.get_y()
            for i, (cell, w) in enumerate(zip(row, col_widths)):
                text = _sanitize_pdf_text(str(cell) if cell is not None else "")
                text = text.replace("**", "")
                x_before = pdf.get_x()
                pdf.multi_cell(w, 5, text, border=0, align="C" if ri > 0 else "C")
                pdf.set_xy(x_before + w, y_before)

            # 绘制该行的边框线
            for i, w in enumerate(col_widths):
                x = pdf.l_margin + sum(col_widths[:i])
                pdf.rect(x, y_before, w, row_height, style="D")

            pdf.set_xy(pdf.l_margin, y_before + row_height)

        pdf.ln(4)

    def generate(
        self,
        output_path: str,
        narrative: str,
        png_paths: dict,
        data_summary: dict,
        selected_sections: list = None,
        title: str = "电商数据分析报告",
    ) -> str:
        from fpdf import FPDF

        if selected_sections is None:
            selected_sections = [s["key"] for s in REPORT_SECTIONS if s["default"]]

        pdf = FPDF(orientation="P", unit="mm", format="A4")
        pdf.set_auto_page_break(auto=True, margin=20)

        self._setup_fonts(pdf)

        now_str = datetime.now().strftime("%Y年%m月%d日 %H:%M")
        CONTENT_WIDTH = 170

        # ═══════════════════════════════════════
        # 封面
        # ═══════════════════════════════════════
        pdf.add_page()

        if self._fonts_ok:
            # 顶部装饰线
            pdf.set_draw_color(15, 30, 60)
            pdf.set_line_width(0.8)
            pdf.line(20, 40, 190, 40)

            pdf.ln(35)

            # 主标题
            pdf.set_font(self.font_name, "", 28)
            pdf.set_text_color(15, 30, 60)
            pdf.cell(0, 16, _sanitize_pdf_text(title), new_x="LMARGIN", new_y="NEXT", align="C")
            pdf.ln(6)

            # 副标题
            pdf.set_font(self.font_serif if self.font_serif != self.font_name else self.font_name, "", 15)
            pdf.set_text_color(80, 100, 140)
            pdf.cell(0, 10, "电商经营数据深度分析报告", new_x="LMARGIN", new_y="NEXT", align="C")
            pdf.ln(10)

            # 分隔装饰
            pdf.set_draw_color(15, 30, 60)
            pdf.set_line_width(0.4)
            pdf.line(60, pdf.get_y(), 150, pdf.get_y())
            pdf.ln(14)

            # 信息区
            pdf.set_font(self.font_name, "", 12)
            pdf.set_text_color(60, 70, 90)
            info_items = [
                f"生成时间：{now_str}",
                "分析引擎：Ollama + Qwen2.5 + LangChain Agent",
                "技术框架：FLAML AutoML + Plotly 可视化 + fpdf2 排版",
                "数据来源：电商销售数据集（经 ETL 管道预处理）",
            ]
            for item in info_items:
                pdf.cell(0, 9, item, new_x="LMARGIN", new_y="NEXT", align="C")

            pdf.ln(14)

            # 底部装饰线
            pdf.set_draw_color(15, 30, 60)
            pdf.set_line_width(0.8)
            pdf.line(20, pdf.get_y(), 190, pdf.get_y())

            # 底部信息
            pdf.ln(10)
            pdf.set_font(self.font_name, "", 9)
            pdf.set_text_color(120, 130, 150)
            pdf.cell(0, 6, "本报告由商务智能 AI 分析平台自动生成", new_x="LMARGIN", new_y="NEXT", align="C")
            pdf.cell(0, 6, "Confidential · 仅供内部决策参考", new_x="LMARGIN", new_y="NEXT", align="C")
        else:
            pdf.set_font("Helvetica", "B", 24)
            pdf.set_text_color(0, 0, 0)
            pdf.ln(40)
            pdf.cell(0, 15, "E-commerce Data Analysis Report", new_x="LMARGIN", new_y="NEXT", align="C")
            pdf.ln(10)
            pdf.set_font("Helvetica", "", 11)
            pdf.cell(0, 8, f"Generated: {now_str}", new_x="LMARGIN", new_y="NEXT", align="C")
            pdf.cell(0, 8, "(Chinese font not found. Install Microsoft YaHei for full support.)", new_x="LMARGIN", new_y="NEXT", align="C")

        pdf.ln(12)

        # 数据摘要卡片
        if self._fonts_ok:
            pdf.set_font(self.font_name, "", 11)
            pdf.set_text_color(40, 50, 70)
            items = [
                f"数据规模：{data_summary.get('total_rows', 'N/A'):,} 行（有效订单 {data_summary.get('valid_rows', 0):,} 笔）  |  "
                f"总销售额：¥{data_summary.get('total_sales', 0):,.0f}  |  "
                f"日期范围：{data_summary.get('date_range', 'N/A')}",
            ]
            for item in items:
                pdf.cell(0, 8, item, new_x="LMARGIN", new_y="NEXT", align="C")

        # 先完成图文编排，确保所有可用图表都落在对应论点处而非文末
        available_pngs = {
            k for k, p in (png_paths or {}).items()
            if p and os.path.exists(p)
        }
        woven_narrative, chart_specs, figure_numbers = _weave_charts_into_narrative(
            narrative, available_pngs, data_summary, selected_sections=selected_sections
        )

        # 只保留叙事里真实存在的章节，避免空章节/错页
        section_markers = {
            "overview": ["一、数据概览", "数据概览"],
            "customer": ["二、客户分析", "客户分析"],
            "sales": ["三、销售分析", "销售分析"],
            "models": ["模型与特征洞察", "模型结果", "AutoML"],
            "features": ["模型与特征洞察", "特征洞察", "特征重要性", "特征重要度"],
            "insights": ["综合业务建议", "综合建议"],
            "summary": ["总结与展望"],
        }
        # models 与 features 合并为同一章时去重，避免 PDF 重复渲染同一节
        dedup_sections = []
        seen_section_texts = set()
        for k in selected_sections:
            if k not in section_markers:
                continue
            sec_txt = _extract_section(woven_narrative, section_markers[k])
            if not sec_txt:
                continue
            sig = sec_txt[:80]
            if sig in seen_section_texts:
                continue
            seen_section_texts.add(sig)
            dedup_sections.append(k)
        selected_sections = dedup_sections

        # ═══════════════════════════════════════
        # 目录
        # ═══════════════════════════════════════
        pdf.add_page()
        if self._fonts_ok:
            pdf.set_text_color(15, 30, 60)
            pdf.set_font(self.font_name, "", 20)
            pdf.cell(0, 14, "目  录", new_x="LMARGIN", new_y="NEXT", align="C")
            pdf.ln(8)

            # 装饰线
            pdf.set_draw_color(15, 30, 60)
            pdf.set_line_width(0.3)
            pdf.line(60, pdf.get_y(), 150, pdf.get_y())
            pdf.ln(10)

            pdf.set_font(self.font_name, "", 12)
            pdf.set_text_color(50, 60, 80)
            section_labels = {s["key"]: s["label"] for s in REPORT_SECTIONS}
            for i, key in enumerate(selected_sections, 1):
                label = section_labels.get(key, key)
                # 用点线连接
                dots = "." * (50 - len(label) - len(str(i)))
                pdf.cell(0, 10, f"  {i}.  {label}  {dots}", new_x="LMARGIN", new_y="NEXT")

        # ═══════════════════════════════════════
        # 正文章节（图文就近穿插）
        # ═══════════════════════════════════════
        import re as _re
        marker_re = _re.compile(_CHART_MARKER_RE_PATTERN)

        def _render_pdf_chart(chart_key: str):
            path = (png_paths or {}).get(chart_key)
            if not path or not os.path.exists(path):
                return
            spec = chart_specs.get(chart_key, {})
            fig_no = figure_numbers.get(chart_key, "")
            fig_title = _sanitize_pdf_text(
                f"图 {fig_no}：{spec.get('title', chart_key)}" if fig_no else spec.get("title", chart_key)
            )
            meta_line = _sanitize_pdf_text(
                f"说明问题：{spec.get('purpose', '')} ｜ "
                f"支撑结论：{spec.get('supports', '')} ｜ "
                f"置图依据：{spec.get('placement_reason', '')}"
            )
            try:
                from PIL import Image as _PILImage
                with _PILImage.open(path) as _im:
                    _w, _h = _im.size
                img_w = min(158.0, 66.0 * _w / max(_h, 1))
                img_h = img_w * _h / max(_w, 1)
                needed_h = img_h + 24.0
                if pdf.get_y() + needed_h > 272:
                    pdf.add_page()
                pdf.ln(2)
                pdf.set_font(self.font_name, "", 9.5)
                pdf.set_text_color(15, 30, 60)
                pdf.cell(CONTENT_WIDTH, 6, fig_title, new_x="LMARGIN", new_y="NEXT", align="C")
                pdf.image(path, x=(210 - img_w) / 2, w=img_w)
                pdf.ln(2)
                pdf.set_font(self.font_name, "", 8)
                pdf.set_text_color(90, 100, 120)
                pdf.set_x(pdf.l_margin + 4)
                pdf.multi_cell(CONTENT_WIDTH - 8, 4.5, meta_line, align="L")
                pdf.set_text_color(30, 40, 60)
                pdf.set_font(self.font_name, "", 10)
                pdf.ln(3)
            except Exception as e:
                pdf.set_font(self.font_name, "", 9)
                pdf.set_text_color(150, 50, 50)
                pdf.cell(0, 6, f"(图表嵌入失败: {e})", new_x="LMARGIN", new_y="NEXT")

        first_section = True
        for key in selected_sections:
            if key not in section_markers:
                continue

            markers = section_markers[key]
            section_text = _extract_section(woven_narrative, markers)
            if not section_text or not self._fonts_ok:
                continue

            if first_section or pdf.get_y() > 165:
                pdf.add_page()
            else:
                pdf.ln(8)
            first_section = False

            # 章节标题（优先使用正文中的真实标题）
            sec_lines = section_text.split("\n")
            first_heading = None
            if sec_lines and sec_lines[0].strip().startswith("## "):
                first_heading = _strip_markdown(sec_lines[0].strip()[3:])
                sec_lines = sec_lines[1:]
            label = _sanitize_pdf_text(
                first_heading or {s["key"]: s["label"] for s in REPORT_SECTIONS}.get(key, key)
            )
            if self._fonts_ok:
                pdf.set_text_color(15, 30, 60)
                pdf.set_font(self.font_name, "", 17)
                pdf.cell(0, 11, label, new_x="LMARGIN", new_y="NEXT")
                pdf.set_draw_color(15, 30, 60)
                pdf.set_line_width(0.45)
                pdf.line(pdf.l_margin, pdf.get_y() + 1, pdf.l_margin + CONTENT_WIDTH, pdf.get_y() + 1)
                pdf.ln(5)
                pdf.set_text_color(30, 40, 60)

            if sec_lines:
                pdf.set_font(self.font_name, "", 10)
                table_buffer = []

                for raw_line in sec_lines:
                    line = raw_line.strip()
                    if not line:
                        if table_buffer:
                            self._render_table_buffer(pdf, table_buffer)
                            table_buffer = []
                        pdf.ln(2)
                        continue

                    # 行内图表占位符 [[CHART:...]]
                    cm = marker_re.match(line)
                    if cm:
                        if table_buffer:
                            self._render_table_buffer(pdf, table_buffer)
                            table_buffer = []
                        _render_pdf_chart(cm.group(1))
                        continue

                    # 处理子标题 ###
                    if line.startswith("### "):
                        if table_buffer:
                            self._render_table_buffer(pdf, table_buffer)
                            table_buffer = []
                        pdf.ln(3)
                        pdf.set_font(self.font_name, "", 12.5)
                        pdf.set_text_color(40, 55, 85)
                        clean_line = _sanitize_pdf_text(_strip_markdown(line[4:]))
                        pdf.cell(CONTENT_WIDTH, 7, clean_line, new_x="LMARGIN", new_y="NEXT")
                        pdf.set_font(self.font_name, "", 10)
                        pdf.set_text_color(30, 40, 60)
                        pdf.ln(1.5)
                        continue

                    # 处理引用 >
                    if line.startswith("> "):
                        if table_buffer:
                            self._render_table_buffer(pdf, table_buffer)
                            table_buffer = []
                        pdf.set_font(self.font_name, "", 9)
                        pdf.set_text_color(60, 72, 92)
                        pdf.set_fill_color(246, 248, 252)
                        clean_line = _sanitize_pdf_text(_strip_markdown(line[2:]))
                        try:
                            pdf.set_x(pdf.l_margin + 3)
                            pdf.multi_cell(CONTENT_WIDTH - 6, 5, clean_line, align="L", fill=True)
                        except Exception:
                            pass
                        pdf.set_text_color(30, 40, 60)
                        pdf.set_font(self.font_name, "", 10)
                        pdf.ln(2)
                        continue

                    # 处理表格行 — 收集到 buffer
                    if line.startswith("|"):
                        cells = [c.strip() for c in line.split("|") if c.strip()]
                        if cells and all(c.startswith("-") or c.startswith(":") or set(c) <= {"-", ":", " "} for c in cells):
                            continue
                        if cells:
                            table_buffer.append(cells)
                        continue

                    if table_buffer:
                        self._render_table_buffer(pdf, table_buffer)
                        table_buffer = []

                    # 列表项
                    if line.startswith("- ") or line.startswith("* "):
                        pdf.set_font(self.font_name, "", 9.2)
                        clean_line = _sanitize_pdf_text(_strip_markdown(line[2:]))
                        try:
                            pdf.set_x(pdf.l_margin + 2)
                            pdf.multi_cell(CONTENT_WIDTH - 4, 5, "• " + clean_line, align="L")
                        except Exception:
                            pass
                        pdf.set_font(self.font_name, "", 10)
                        continue

                    # 编号列表
                    ol_match = _re.match(r'^(\d+)\.\s+(.+)$', line)
                    if ol_match:
                        pdf.set_font(self.font_name, "", 9.2)
                        clean_line = _sanitize_pdf_text(_strip_markdown(ol_match.group(2)))
                        try:
                            pdf.set_x(pdf.l_margin + 2)
                            pdf.multi_cell(CONTENT_WIDTH - 4, 5, f"{ol_match.group(1)}. {clean_line}", align="L")
                        except Exception:
                            pass
                        pdf.set_font(self.font_name, "", 10)
                        continue

                    # 普通段落
                    clean_line = _sanitize_pdf_text(_strip_markdown(line))
                    if not clean_line:
                        continue

                    try:
                        pdf.multi_cell(CONTENT_WIDTH, 5.5, clean_line, align="L")
                    except Exception:
                        clean_line = clean_line[:120] + "..."
                        pdf.multi_cell(CONTENT_WIDTH, 5.5, clean_line, align="L")

                if table_buffer:
                    self._render_table_buffer(pdf, table_buffer)

        # ═══════════════════════════════════════
        # 尾注（仅当末页仍有空间时，不单独占页）
        # ═══════════════════════════════════════
        if self._fonts_ok and pdf.get_y() < 200:
            pdf.ln(8)
            pdf.set_font(self.font_name, "", 9)
            pdf.set_text_color(100, 110, 130)
            pdf.cell(0, 6, f"— 报告结束 · 生成时间 {now_str} —", new_x="LMARGIN", new_y="NEXT", align="C")

        # ── 保存 ──
        pdf.output(output_path)
        return output_path

    def _render_table_buffer(self, pdf, table_buffer):
        """将表格 buffer 渲染为正式带边框表格"""
        if not table_buffer or len(table_buffer) < 1:
            return

        headers = table_buffer[0]
        rows = table_buffer[1:] if len(table_buffer) > 1 else []

        # 过滤掉看起来不像数据的行
        valid_rows = []
        for row in rows:
            if len(row) == len(headers) and not all(
                set(c) <= {"-", ":", " "} or c in ("", "-") for c in row
            ):
                valid_rows.append(row)

        if not valid_rows:
            return

        # 计算列宽
        CONTENT_WIDTH = 170
        col_widths = [CONTENT_WIDTH / len(headers)] * len(headers)

        # 检查是否需要换页
        estimated_height = (len(valid_rows) + 1) * 7 + 10
        if pdf.get_y() + estimated_height > 270:
            pdf.add_page()

        self._draw_table(pdf, headers, valid_rows, col_widths, font_size=8)
        pdf.ln(2)

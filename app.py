"""
商务智能分析平台 — Gradio 网页界面
启动: python gradio_app_v3.py
端口: 7862
"""
import sys
import io
import os
import re
import json
import traceback
import html as _html

# Windows GBK 编码处理
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, '.')

import gradio as gr
import pandas as pd

from core.agent import run_agent_question
from analytics.auto_pipeline import detect_columns_report, detect_columns, run_full_pipeline, pipeline_summary, collect_model_warnings
from config import AUTOML_TIME_BUDGET
from analytics.visualization_module import (
    _load_data, sales_trend_chart, category_pie_chart, region_bar_chart,
    rfm_scatter_3d, return_rate_chart, feature_importance_chart, profit_chart,
)
from ui.overview_dashboard import (
    MARKUP as OVD_MARKUP, CSS as OVD_CSS, JS as OVD_JS,
    SUBTITLE as OVD_SUBTITLE,
    build_payload as ovd_build_payload,
)
from analytics import overview_metrics
from analytics.report_module import generate_full_report, REPORT_SECTIONS
from ui.ui_icons import icon_svg as ico, icon_vars as _icon_vars
from core import tools
import config
from core import dataset_state

# ═══════════════════════════════════════════════════════════
# 全局状态
# ═══════════════════════════════════════════════════════════

_current_data_label = config.get_dataset_label()

QUICK_QUESTIONS = [
    "本月 GMV 与环比情况如何？",
    "哪些品类退货率最高？",
    "客户分群情况，高价值客户占比多少？",
    "哪些特征对销售额影响最大？",
    "帮我预测最近一个月的销售额",
]


def source_chip():
    """顶栏「当前数据源」chip 的 HTML。"""
    return f'<span class="source-chip">{_current_data_label}</span>'


# ═══════════════════════════════════════════════════════════
# Tab 1: 智能对话
# ═══════════════════════════════════════════════════════════

try:
    from markdown_it import MarkdownIt

    _MD = MarkdownIt("commonmark", {"html": False, "linkify": False})
    _MD.enable(["table", "strikethrough"])
except Exception:  # pragma: no cover
    _MD = None


def _fix_glued_tables(text):
    """修复模型把多行表格挤成一行（``||`` 连接）的 Markdown。"""
    lines = (text or "").split("\n")
    out, i = [], 0
    sep = re.compile(r"^\s*\|[\s:|-]+\|\s*$")
    while i < len(lines):
        line = lines[i]
        strip = line.strip()
        if strip.startswith("|") and i + 1 < len(lines) and sep.match(lines[i + 1]):
            header = [c for c in strip.strip("|").split("|") if c.strip()]
            n = max(len(header), 1)
            out.append(line)
            out.append(lines[i + 1])
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                raw = lines[i].strip()
                for piece in raw.split("||"):
                    p = piece.strip().strip("|").strip()
                    if not p:
                        continue
                    cells = [c.strip() for c in p.split("|")]
                    if len(cells) == n and any(cells):
                        out.append("| " + " | ".join(cells) + " |")
                    else:
                        out.append(piece)
                i += 1
            if i < len(lines) and lines[i].strip():
                out.append("")
            continue
        out.append(line)
        i += 1
    return "\n".join(out)


def _chat_md(text):
    """智能体回答的 Markdown → 气泡内 HTML。"""
    text = _fix_glued_tables(str(text or ""))
    if _MD is not None:
        try:
            return _MD.render(text)
        except Exception:
            pass
    return _html.escape(text).replace("\n", "<br>")


def _chat_bubbles_html(history):
    """对话历史 → 气泡 HTML（对齐原型 .bubble 结构）。"""
    history = list(history or [])
    if not history:
        return (
            '<div class="chat-body">'
            '<div class="bubble bot"><div class="avatar">AI</div>'
            '<div class="msg">你好，我是数据分析助手。用自然语言提问即可，例如：'
            '<b>本月 GMV 与环比</b>、<b>退货率最高的品类</b>、<b>Top 10 高价值客户</b>。</div></div>'
            '</div>'
        )
    parts = []
    for m in history:
        role = (m or {}).get("role")
        content = (m or {}).get("content")
        if role == "user":
            parts.append('<div class="bubble user"><div class="avatar">我</div>'
                         '<div class="msg">' + _chat_md(content) + '</div></div>')
        else:
            parts.append('<div class="bubble bot"><div class="avatar">AI</div>'
                         '<div class="msg">' + _chat_md(content) + '</div></div>')
    return '<div class="chat-body">' + "".join(parts) + '</div>'


def chat_step(message, history):
    """一轮问答：调用智能体，返回 (气泡 HTML, 新历史, 清空后的输入框)。"""
    history = list(history or [])
    question = (message or "").strip()
    if not question:
        return _chat_bubbles_html(history), history, ""
    try:
        result = run_agent_question(question, history=history)
        answer = result.get("answer") or ""
        if not answer and result.get("messages"):
            answer = str(result["messages"][-1].content)
    except Exception as e:
        answer = f"请求失败：{e}"
    history.append({"role": "user", "content": question})
    history.append({"role": "assistant", "content": answer})
    return _chat_bubbles_html(history), history, ""


def clear_chat_step():
    return _chat_bubbles_html([]), [], ""


# 气泡区贴底（js_on_load 注入，聊天 HTML 重新渲染后自动滚到最新一条）
CHAT_JS = """
(function () {
  function toBottom() {
    var body = element.querySelector('.chat-body');
    if (body) { body.scrollTop = body.scrollHeight; }
  }
  toBottom();
  setTimeout(toBottom, 80);
  try {
    var mo = new MutationObserver(function () { toBottom(); });
    mo.observe(element, { childList: true, subtree: true });
  } catch (e) {}
  if (typeof watch === 'function') {
    watch('value', function () { setTimeout(toBottom, 40); });
  }
})();
"""


# ═══════════════════════════════════════════════════════════
# ═══════════════════════════════════════════════════════════
# Tab 0: 数据导入
# ═══════════════════════════════════════════════════════════

def _detect_encoding(file_path):
    with open(file_path, 'rb') as f:
        raw = f.read()
    for enc in ["utf-8", "gb18030", "gbk", "gb2312", "latin-1"]:
        try:
            raw.decode(enc)
            return enc
        except (UnicodeDecodeError, UnicodeError):
            continue
    return "latin-1"


ROLE_LABELS = {
    "order_id": "订单号", "customer_id": "客户ID", "order_date": "下单日期",
    "total_amount": "销售额", "category": "品类", "returned": "是否退货",
    "region": "地区", "quantity": "数量", "product_id": "商品ID",
    "payment_method": "支付方式", "customer_gender": "客户性别",
    "shipping_cost": "运费", "cost_price": "成本价", "profit_margin": "利润率",
}
LABEL_ROLES = {v: k for k, v in ROLE_LABELS.items()}


def _dataset_info_html(file_name=None, rows=None, cols=None, updated=None, source="上传数据集"):
    def row(k, v):
        return f'<div class="ds-row"><span>{k}</span><span>{v}</span></div>'
    if not file_name:
        return (row("文件名", "—") + row("行数", "—") + row("列数", "—")
                + row("更新时间", "—") + row("数据源", "—"))
    return (row("文件名", file_name)
            + row("行数", f"{rows:,}" if rows else "—")
            + row("列数", cols if cols else "—")
            + row("更新时间", updated or "—")
            + row("数据源", source))


def _quality_stats_html(df):
    if df is None:
        items = [("完整度", "—", "上传后自动计算"), ("缺失值", "—", "—"),
                 ("重复行", "—", "—"), ("异常值", "—", "—")]
    else:
        miss = int(df.isna().sum().sum())
        completeness = 100.0 * (1 - miss / df.size) if df.size else 100.0
        dup = int(df.duplicated().sum())
        top_miss = ""
        if miss:
            try:
                col = df.isna().sum().sort_values(ascending=False).index[0]
                top_miss = f"集中在「{col}」列"
            except Exception:
                top_miss = ""
        anom, anom_note = 0, "金额 > P99.9"
        hit = False
        for c in ("total_amount", "price", "销售额", "amount"):
            if c in df.columns:
                s_num = pd.to_numeric(df[c], errors="coerce")
                q = s_num.quantile(0.999)
                if pd.notna(q):
                    anom = int((s_num > q).sum())
                hit = True
                break
        if not hit:
            anom_note = "无数值金额列"
        items = [("完整度", f"{completeness:.1f}%", f"缺失值占比 {100 - completeness:.1f}%"),
                 ("缺失值", f"{miss}", top_miss or "无缺失"),
                 ("重复行", f"{dup}", "按整行去重"),
                 ("异常值", f"{anom}", anom_note)]
    cards = "".join(
        f'<div class="stat"><div class="k">{k}</div><div class="v">{v}</div><div class="s">{sub}</div></div>'
        for k, v, sub in items
    )
    return f'<div class="stat-grid">{cards}</div>'


def _map_rows(df, mapping):
    col_role = {c: r for r, c in mapping.items() if c}
    rows = []
    for c in df.columns:
        role = col_role.get(c)
        rows.append([str(c), ROLE_LABELS.get(role, "") if role else "",
                     "已映射" if role else "未映射"])
    return rows


def _read_sample(file, nrows=20000):
    enc = _detect_encoding(file.name)
    return pd.read_csv(file.name, encoding=enc, nrows=nrows), enc


def _table_to_lists(table):
    if table is None:
        return []
    if hasattr(table, "values"):
        return table.values.tolist()
    if isinstance(table, list):
        return [list(r) for r in table]
    return []


def _parse_mapping(table, columns):
    mapping, problems = {}, []
    for row in _table_to_lists(table):
        if len(row) < 2:
            continue
        raw = str(row[0]).strip() if row[0] is not None else ""
        std = str(row[1]).strip() if row[1] is not None else ""
        if not std or not raw or std.lower() == "nan":
            continue
        role = LABEL_ROLES.get(std)
        if role is None:
            problems.append(f"「{std}」不是可识别的标准字段")
            continue
        if raw not in columns:
            problems.append(f"原始列「{raw}」不在文件中")
            continue
        mapping[role] = raw
    if "order_date" not in mapping:
        problems.append("必须指定「下单日期」")
    if "total_amount" not in mapping:
        problems.append("必须指定「销售额」")
    return mapping, "；".join(problems)


def _initial_dataset_state():
    artifacts_dir = config.get_artifacts_dir()
    path = os.path.join(artifacts_dir, "预处理结果.csv")
    if not os.path.exists(path):
        return [], _dataset_info_html(), _quality_stats_html(None), ""
    try:
        df = pd.read_csv(path, nrows=20000)
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            total = max(0, sum(1 for _ in f) - 1)
        mapping = detect_columns(df)
        rows = _map_rows(df, mapping)
        mode = config.get_data_mode()
        name = config.get_dataset_label()
        source = "内置电商数据" if mode == "builtin" else "上传数据集"
        info = _dataset_info_html(name, total, len(df.columns),
                                  pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"), source)
        return rows, info, _quality_stats_html(df), f"已识别 {len([v for v in mapping.values() if v])} 个关键列"
    except Exception:
        return [], _dataset_info_html(), _quality_stats_html(None), ""


def on_file_upload(file):
    if file is None:
        return [], _dataset_info_html(), _quality_stats_html(None), ""
    try:
        df, enc = _read_sample(file)
        with open(file.name, "r", encoding=enc) as f:
            total_rows = max(0, sum(1 for _ in f) - 1)
        mapping = detect_columns(df)
        rows = _map_rows(df, mapping)
        info = _dataset_info_html(os.path.basename(file.name), total_rows, len(df.columns),
                                  pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"), "上传数据集")
        stats = _quality_stats_html(df)
        n = len([v for v in mapping.values() if v])
        unused = [c for c in df.columns if c not in set(v for v in mapping.values() if v)]
        summary = f"已识别 {n} 个关键列"
        if unused:
            summary += f" · 未映射 {len(unused)} 列将作为特征保留"
        if not mapping.get("order_date") or not mapping.get("total_amount"):
            summary += " · ⚠️ 请手动填写必填字段"
        return rows, info, stats, summary
    except Exception as e:
        return [], _dataset_info_html(), _quality_stats_html(None), f"读取失败: {e}"


def apply_mapping(file, table):
    if file is None:
        return table, "请先上传 CSV 文件"
    try:
        df, _ = _read_sample(file, nrows=200)
    except Exception as e:
        return table, f"读取失败: {e}"
    rows = _table_to_lists(table)
    mapping, err = _parse_mapping(rows, df.columns)
    if err:
        return rows, f"⚠️ {err}"
    known = set(mapping.values())
    new_rows = []
    for row in rows:
        raw = str(row[0]).strip() if row and row[0] is not None else ""
        new_rows.append([raw, row[1] if len(row) > 1 else "",
                         "已映射" if raw in known else "未映射"])
    return new_rows, f"✅ 映射已应用：{len(mapping)} 个标准字段"


def run_from_table(file, table):
    if file is None:
        return "请先上传 CSV 文件", "", source_chip()
    try:
        df, _ = _read_sample(file, nrows=200)
    except Exception as e:
        return f"读取失败: {e}", "", source_chip()
    mapping, err = _parse_mapping(table, df.columns)
    if err:
        return f"⚠️ {err}", "", source_chip()
    return run_pipeline(
        file,
        mapping.get("order_id"), mapping.get("customer_id"),
        mapping.get("total_amount"), mapping.get("order_date"),
        mapping.get("category"), mapping.get("returned"),
    )


def reset_all():
    out = reset_data()
    rows, info, stats, summary = _initial_dataset_state()
    return (out[0], out[1], out[2], info, stats, rows, summary)


def run_pipeline(file, order_id, customer_id, amount_col, date_col,
                 category_col, returned_col, time_budget=AUTOML_TIME_BUDGET):
    global _current_data_label

    if file is None:
        return "请先上传 CSV 文件", "", source_chip()

    if not amount_col or not amount_col.strip():
        return "请至少指定「销售金额」列", "", source_chip()
    if not date_col or not date_col.strip():
        return "请至少指定「订单日期」列", "", source_chip()

    overrides = {}
    if order_id and order_id.strip():
        overrides["order_id"] = order_id.strip()
    if customer_id and customer_id.strip():
        overrides["customer_id"] = customer_id.strip()
    if amount_col and amount_col.strip():
        overrides["total_amount"] = amount_col.strip()
    if date_col and date_col.strip():
        overrides["order_date"] = date_col.strip()
    if category_col and category_col.strip():
        overrides["category"] = category_col.strip()
    if returned_col and returned_col.strip():
        overrides["returned"] = returned_col.strip()

    progress_lines = []
    before = dataset_state.snapshot()
    previous_label = _current_data_label

    def progress_callback(msg):
        progress_lines.append(msg)

    try:
        progress_callback("开始全流程分析...")
        progress_callback(f"文件: {os.path.basename(file.name)}")

        import analytics.auto_pipeline as ap
        original_detect = ap.detect_columns

        def patched_detect(df):
            result = original_detect(df)
            for role, col in overrides.items():
                if col in df.columns:
                    result[role] = col
            return result

        ap.detect_columns = patched_detect

        try:
            results = ap.run_full_pipeline(
                file.name,
                output_dir=config.DYNAMIC_DATA_DIR,
                time_budget=int(time_budget),
                progress_callback=progress_callback,
            )
        finally:
            ap.detect_columns = original_detect

        tools.reload_from_dir(config.DYNAMIC_DATA_DIR)
        _current_data_label = os.path.basename(file.name)

        summary = pipeline_summary(results)
        problems = collect_model_warnings(results)
        status = (
            f"分析完成（部分模型异常） | 数据源: {_current_data_label}"
            if problems
            else f"分析完成 | 数据源: {_current_data_label}"
        )
        progress_text = "\n".join(progress_lines)

        return f"{summary}\n\n---\n### 执行日志\n```\n{progress_text}\n```", status, source_chip()

    except Exception as e:
        progress_text = "\n".join(progress_lines)
        rollback_note = ""
        try:
            dataset_state.restore(before)
            _current_data_label = previous_label
        except Exception as rollback_exc:  # 回滚失败时至少让用户看到原因
            rollback_note = f"\n\n⚠️ 数据源回滚失败: {rollback_exc}"
        return (
            f"分析失败: {e}{rollback_note}\n\n---\n### 执行日志\n```\n"
            f"{progress_text}\n```\n\n```\n{traceback.format_exc()}\n```",
            "",
            source_chip(),
        )

def reset_data():
    global _current_data_label
    dataset_state.reset_to_builtin()
    _current_data_label = config.get_dataset_label()
    return "已恢复为内置电商数据", f"数据源：{config.DEFAULT_DATASET_LABEL}", source_chip()


# ═══════════════════════════════════════════════════════════
# Tab: 可视化面板 (新增)
# ═══════════════════════════════════════════════════════════

def refresh_visualization():
    """刷新经营总览看板（ECharts），返回给 gr.HTML 的 JSON 字符串。

    每张图单独 try/except：某张图（比如模型特征重要性）失败时只让它显示
    「暂无数据」，不会拖垮整个看板。
    """
    artifacts_dir = config.get_artifacts_dir()

    def _safe(fn):
        try:
            return fn(data_dir=artifacts_dir)
        except Exception:
            return None

    charts = {
        "sales_trend": _safe(sales_trend_chart),
        "category_pie": _safe(category_pie_chart),
        "region_bar": _safe(region_bar_chart),
        "rfm_scatter": _safe(rfm_scatter_3d),
        "return_rate": _safe(return_rate_chart),
        "feature_importance": _safe(feature_importance_chart),
        "profit": _safe(profit_chart),
    }

    # 口径层：KPI 与金额类图表改用指标注册表（与「智能问数」同一条 SQL）。
    # 拿不到就整体回退到上面的 CSV 结果，看板不会因此报错。
    governed_kpis = {}
    governed_charts = {}
    basis = ""
    footnote = ""
    try:
        governed_kpis = overview_metrics.governed_kpis()
        governed_charts = overview_metrics.governed_charts()
        basis = overview_metrics.basis_label()
        footnote = overview_metrics.footnote()
    except Exception:
        governed_kpis, governed_charts, basis, footnote = {}, {}, "", ""
    charts.update(governed_charts)

    try:
        df, rfm_df, _, _, _ = _load_data(artifacts_dir)
    except Exception:
        df, rfm_df = None, None

    missing = sum(1 for v in charts.values() if v is None)
    note = f" · {missing} 项无数据" if missing else ""
    status = (
        f"更新于 {pd.Timestamp.now().strftime('%H:%M:%S')}"
        f" · 数据源: {_current_data_label}{note}"
    )
    subtitle = f"{OVD_SUBTITLE} · 口径：{basis}" if basis else OVD_SUBTITLE
    return ovd_build_payload(
        charts, df, rfm_df, status,
        footnote=footnote, governed_kpis=governed_kpis, subtitle=subtitle,
    )


def _empty_chart(title="暂无数据"):
    """返回空状态图表"""
    import plotly.graph_objects as go
    fig = go.Figure()
    fig.add_annotation(
        text="暂无数据<br><span style='font-size:12px;color:#9aa5b4;'>请先在「数据导入」标签页上传 CSV</span>",
        x=0.5, y=0.5, showarrow=False,
        font=dict(size=14, color="#9aa5b4"),
    )
    fig.update_layout(
        template="plotly_white",
        title=title,
        margin=dict(l=20, r=20, t=45, b=20),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )
    return fig


# ═══════════════════════════════════════════════════════════
# Tab: 报告生成 (新增)
# ═══════════════════════════════════════════════════════════

def generate_report(include_overview, include_customer, include_sales,
                    include_models, include_features, include_insights,
                    use_llm):
    """生成完整报告，返回 HTML 预览 + 文件路径"""
    # 构建章节列表
    section_flags = {
        "overview": include_overview,
        "customer": include_customer,
        "sales": include_sales,
        "models": include_models,
        "features": include_features,
        "insights": include_insights,
    }
    selected = [k for k, v in section_flags.items() if v]

    if not selected:
        return ("<div style='color:#ea4335;padding:40px;text-align:center;'>请至少选择一个报告章节</div>",
                None, None, "未选择章节")

    progress_lines = []

    def progress_cb(msg):
        progress_lines.append(msg)

    try:
        result = generate_full_report(
            data_dir=config.get_artifacts_dir(),
            sections=selected,
            use_llm=use_llm,
            progress_callback=progress_cb,
        )

        html_preview = result["html"]
        pdf_path = result.get("pdf_path")
        md_path = result.get("markdown_path")
        progress_text = "\n".join(progress_lines)

        status = f"报告生成完成 · {pd.Timestamp.now().strftime('%H:%M:%S')}\n\n```\n{progress_text}\n```"

        return html_preview, pdf_path, md_path, status

    except Exception as e:
        error_html = f"""<div style="color:#ea4335;padding:40px;text-align:center;">
        <h3>报告生成失败</h3>
        <p>{e}</p>
        <pre style="text-align:left;font-size:11px;">{traceback.format_exc()}</pre>
        </div>"""
        return error_html, None, None, f"失败: {e}"


# ═══════════════════════════════════════════════════════════
# CSS 主题（从 v2 继承 + 扩展）
# ═══════════════════════════════════════════════════════════

CSS_THEME = """
:root {
""" + _icon_vars() + """
    /* ── 设计令牌（与全站原型一致）── */
    --bg:#f3f5fb; --card:#ffffff; --ink:#0f172a; --ink-2:#475569; --muted:#94a3b8;
    --line:#e8edf5; --brand:#2563eb; --brand-2:#7c3aed; --green:#10b981;
    --red:#ef4444; --amber:#f59e0b; --cyan:#06b6d4;
    --shadow:0 1px 2px rgba(16,24,40,.04),0 10px 30px -18px rgba(16,24,40,.22);
    --radius:16px;
    --ease-out:cubic-bezier(0.23,1,0.32,1);
    --ease-in-out:cubic-bezier(0.77,0,0.175,1);

    /* ── Gradio 兼容令牌 ── */
    --font-sans:'Segoe UI','Microsoft YaHei','PingFang SC','Helvetica Neue',Arial,sans-serif;
    --font-mono:'Cascadia Code',Consolas,monospace;
    --color-primary:#2563eb; --color-primary-hover:#1d4ed8; --color-primary-soft:#eef3ff;
    --color-secondary:#7c3aed; --color-accent:#f59e0b;
    --color-background:#f3f5fb; --color-surface:#ffffff; --color-surface-sunken:#f6f8fc;
    --color-foreground:#0f172a; --color-foreground-strong:#0f172a;
    --color-muted:#f1f4fa; --color-muted-foreground:#475569;
    --color-border:#e8edf5; --color-border-strong:#d7dfec;
    --color-destructive:#ef4444; --color-ring:#2563eb;
    --space-1:4px; --space-2:8px; --space-3:12px; --space-4:16px;
    --space-5:20px; --space-6:24px; --space-7:32px;
    --radius-sm:8px; --radius-md:10px; --radius-lg:14px; --radius-pill:999px;
    --shadow-sm:0 1px 2px rgba(16,24,40,.05);
    --shadow-md:0 10px 24px -14px rgba(16,24,40,.20);
    --shadow-lg:0 18px 40px -20px rgba(16,24,40,.28);
    --duration-fast:150ms; --duration-base:180ms;
    --ease:var(--ease-out);
    --sidebar-width:234px; --header-height:58px;
}

* { box-sizing: border-box; }
body {
    margin: 0 !important;
    background:
      radial-gradient(1200px 500px at 8% -10%, #e8eeff 0%, rgba(232,238,255,0) 55%),
      radial-gradient(900px 500px at 100% 0%, #f3e9ff 0%, rgba(243,233,255,0) 50%),
      var(--bg) !important;
    font-family: var(--font-sans);
    color: var(--ink);
    -webkit-font-smoothing: antialiased;
}
.gradio-container {
    max-width: none !important; margin: 0 !important; padding: 0 !important;
    font-family: var(--font-sans) !important; font-size: 14px !important;
    color: var(--ink) !important; background: transparent !important;
}
.gradio-container .contain { padding: 0 !important; }
.gradio-container .main { padding: 0 !important; }
footer { display: none !important; }
.gradio-container :focus-visible { outline: 2px solid var(--brand) !important; outline-offset: 2px !important; }

/* ── 外壳：左栏 + 主区 ── */
.app-shell { gap: 0 !important; align-items: stretch !important; min-height: 100vh !important; flex-wrap: nowrap !important; }
.nav-col {
    flex: 0 0 var(--sidebar-width) !important; width: var(--sidebar-width) !important;
    max-width: var(--sidebar-width) !important; min-width: var(--sidebar-width) !important;
    background: rgba(255,255,255,.86) !important; backdrop-filter: saturate(160%) blur(14px);
    border-right: 1px solid var(--line) !important; border-radius: 0 !important;
    padding: 18px 13px 16px !important; gap: 4px !important;
    position: sticky !important; top: 0 !important; height: 100vh !important;
    align-self: flex-start !important; display: flex !important; flex-direction: column !important;
}
.brand { display: flex; align-items: center; gap: 10px; font-weight: 800; font-size: 15px; padding: 4px 8px 14px; color: var(--ink); }
.brand .logo {
    width: 30px; height: 30px; border-radius: 9px; flex: 0 0 30px;
    background: linear-gradient(135deg, var(--brand), var(--brand-2));
    display: grid; place-items: center; color: #fff;
    box-shadow: 0 6px 14px -6px rgba(37,99,235,.7);
}
.brand .logo svg { width: 16px; height: 16px; }
button.nav-btn {
    width: 100% !important; text-align: left !important;
    background: transparent !important; border: 0 !important; box-shadow: none !important;
    color: var(--ink-2) !important; font-size: 13.5px !important; font-weight: 600 !important;
    padding: 10px 12px !important; border-radius: 11px !important; margin: 1px 0 !important;
    transition: background 150ms var(--ease-out), color 150ms var(--ease-out), box-shadow 150ms var(--ease-out) !important;
}
@media (hover:hover) and (pointer:fine) {
    button.nav-btn:hover { background: #eef3ff !important; color: #1d4ed8 !important; }
}
button.nav-btn.selected {
    background: linear-gradient(135deg, #e8efff, #f1e9ff) !important; color: #1d4ed8 !important;
    box-shadow: inset 0 0 0 1px #dbe6ff !important;
}
.sidebar-foot { margin-top: auto; padding: 10px 12px 0; border-top: 1px solid var(--line); font-size: 11px; color: var(--muted); line-height: 1.7; }

.main-col { flex: 1 1 auto !important; min-width: 0 !important; padding: 0 !important; gap: 0 !important; }
.topbar {
    display: flex !important; align-items: center !important; gap: 14px !important;
    padding: 14px 30px !important; margin-bottom: 0 !important;
    background: rgba(255,255,255,.80) !important; backdrop-filter: saturate(160%) blur(14px);
    border: 0 !important; border-bottom: 1px solid var(--line) !important; border-radius: 0 !important;
    box-shadow: none !important; position: sticky !important; top: 0 !important; z-index: 20 !important;
    min-height: var(--header-height); white-space: nowrap; overflow: visible !important;
}
.topbar > * { flex: 0 0 auto !important; width: auto !important; min-width: 0 !important; }
.topbar .spacer { flex: 1 1 auto !important; }
.page-title { font-size: 16px !important; font-weight: 800 !important; color: var(--ink) !important; letter-spacing: .2px; padding: 0 !important; border: 0 !important; margin: 0 !important; }
.topbar-label { font-size: 12.5px; color: var(--muted); }
.source-chip {
    display: inline-flex; align-items: center; gap: 7px; padding: 7px 13px; border-radius: 999px;
    background: #eef3ff; border: 1px solid #dce6ff; color: #1d4ed8;
    font-size: 12.5px; font-weight: 700; white-space: nowrap;
}
.source-chip::before { content: ""; width: 7px; height: 7px; border-radius: 50%; background: var(--green); box-shadow: 0 0 0 3px rgba(16,185,129,.16); }
.topbar-note { font-size: 12px !important; color: var(--muted) !important; white-space: nowrap; padding-left: 0 !important; border-left: 0 !important; margin: 0 !important; }

/* ── 页面内容 ── */
.page { padding: 20px 24px 48px !important; }
.page-hint { font-size: 13px; color: var(--ink-2); margin: 4px 0 16px !important; line-height: 1.8; }
.card-header { font-size: 14px; font-weight: 700; color: var(--ink); display: flex; align-items: center; gap: 8px; margin-bottom: 10px; padding-bottom: 0; border-bottom: 0; }
.card-header::before { content: ""; width: 9px; height: 9px; border-radius: 3px; background: var(--brand); flex: 0 0 9px; }
.card-header svg { width: 15px; height: 15px; }
.step-badge { display: inline-block; padding: 2px 9px; border-radius: 999px; background: rgba(37,99,235,.10); color: var(--brand); font-size: 11px; font-weight: 700; }
.cap-tag { display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 11.5px; background: #eef3ff; color: #1d4ed8; margin: 2px; font-weight: 600; }
.card { background: var(--card) !important; border: 1px solid var(--line) !important; border-radius: var(--radius) !important; box-shadow: var(--shadow) !important; padding: 16px 18px !important; margin-bottom: 16px !important; }

/* ── 按钮 ── */
button.primary {
    background: linear-gradient(135deg, var(--brand), #1d4ed8) !important; border: 0 !important;
    color: #fff !important; font-weight: 700 !important; font-size: 13px !important;
    padding: 9px 16px !important; border-radius: 10px !important;
    box-shadow: 0 8px 18px -10px rgba(37,99,235,.9) !important;
    transition: transform 160ms var(--ease-out), box-shadow 160ms var(--ease-out) !important;
}
@media (hover:hover) and (pointer:fine) {
    button.primary:hover:not(:disabled) { transform: translateY(-1px) !important; box-shadow: 0 12px 22px -10px rgba(37,99,235,.95) !important; }
}
button.primary:active:not(:disabled) { transform: scale(.97) !important; }
button.secondary { background: #fff !important; border: 1px solid var(--line) !important; color: var(--ink-2) !important; font-weight: 600 !important; border-radius: 10px !important; }
@media (hover:hover) and (pointer:fine) {
    button.secondary:hover:not(:disabled) { border-color: #c7d5f0 !important; color: var(--brand) !important; background: #fbfdff !important; }
}
button.primary:disabled, button.secondary:disabled { opacity: .55 !important; cursor: not-allowed !important; transform: none !important; }

/* 线性图标按钮 */
button.ic-refresh, button.ic-play, button.ic-reset, button.ic-search { display: inline-flex !important; align-items: center !important; gap: 7px !important; }
button.ic-refresh::before, button.ic-play::before, button.ic-reset::before, button.ic-search::before { content: ""; display: inline-block; width: 1em; height: 1em; background-color: currentColor; }
button.ic-play::before { -webkit-mask: var(--ic-play) no-repeat center/contain; mask: var(--ic-play) no-repeat center/contain; }
button.ic-refresh::before { -webkit-mask: var(--ic-refresh) no-repeat center/contain; mask: var(--ic-refresh) no-repeat center/contain; }
button.ic-reset::before { -webkit-mask: var(--ic-reset) no-repeat center/contain; mask: var(--ic-reset) no-repeat center/contain; }
button.ic-search::before { -webkit-mask: var(--ic-search) no-repeat center/contain; mask: var(--ic-search) no-repeat center/contain; }
.gradio-container .ic-calendar label span::before, .gradio-container .ic-coin label span::before { content: ""; display: inline-block; width: 1em; height: 1em; margin-right: 6px; vertical-align: -.15em; background-color: var(--muted); }
.gradio-container .ic-calendar label span::before { -webkit-mask: var(--ic-calendar) no-repeat center/contain; mask: var(--ic-calendar) no-repeat center/contain; }
.gradio-container .ic-coin label span::before { -webkit-mask: var(--ic-coin) no-repeat center/contain; mask: var(--ic-coin) no-repeat center/contain; }

/* ── 输入 / 上传 / 面板 ── */
.gradio-container input[type="text"], .gradio-container input[type="number"], .gradio-container textarea, .gradio-container select {
    border-radius: 10px !important; border: 1px solid var(--line) !important; background: #fbfdff !important;
    font-size: 13px !important; color: var(--ink) !important;
    transition: border-color 150ms var(--ease-out), box-shadow 150ms var(--ease-out) !important;
}
.gradio-container input[type="text"]:focus, .gradio-container input[type="number"]:focus, .gradio-container textarea:focus, .gradio-container select:focus {
    border-color: #b9ccf4 !important; box-shadow: 0 0 0 3px rgba(37,99,235,.10) !important; outline: none !important;
}
.gradio-container label { font-size: 12px !important; font-weight: 700 !important; color: var(--ink-2) !important; }
.file-preview { border: 2px dashed #c9d6ef !important; background: linear-gradient(180deg, #fbfdff, #f3f7ff) !important; border-radius: 14px !important; }
.output-panel, .report-preview { background: #fbfdff !important; border: 1px solid var(--line) !important; border-radius: 14px !important; padding: 16px !important; }
.report-preview { min-height: 460px; max-height: 700px; overflow-y: auto; }
.report-preview img { max-width: 100% !important; height: auto !important; }
.output-panel { max-height: 620px; overflow-y: auto; }
hr { border: none !important; border-top: 1px solid var(--line) !important; margin: 20px 0 !important; }

/* ── 对话 ── */
.chatbot { border-radius: 14px !important; border: 1px solid var(--line) !important; background: #fbfdff !important; min-height: 480px !important; }
button.quick-btn { width: 100% !important; text-align: left !important; background: #fbfdff !important; border: 1px solid var(--line) !important; color: var(--ink-2) !important; border-radius: 10px !important; font-weight: 600 !important; font-size: 12.5px !important; padding: 9px 12px !important; }
@media (hover:hover) and (pointer:fine) {
    button.quick-btn:hover { border-color: #b9ccf4 !important; color: var(--brand) !important; background: #f2f7ff !important; }
}

/* 滚动条 */
* { scrollbar-width: thin; scrollbar-color: #cbd5e1 transparent; }
*::-webkit-scrollbar { width: 10px; height: 10px; }
*::-webkit-scrollbar-thumb { background: #cbd5e1; border-radius: 999px; border: 3px solid transparent; background-clip: content-box; }
*::-webkit-scrollbar-track { background: transparent; }

/* 响应式 */
@media (max-width: 1100px) {
    .nav-col { flex: 0 0 200px !important; width: 200px !important; max-width: 200px !important; min-width: 200px !important; }
}
@media (max-width: 768px) {
    .app-shell { flex-direction: column !important; }
    .nav-col { position: static !important; width: 100% !important; max-width: 100% !important; min-width: 100% !important; height: auto !important; flex: 0 0 auto !important; flex-direction: row !important; flex-wrap: wrap !important; align-items: center !important; gap: 6px !important; padding: 12px !important; border-right: 0 !important; border-bottom: 1px solid var(--line) !important; }
    .nav-col .brand, .nav-col .sidebar-foot { display: none !important; }
    button.nav-btn { width: auto !important; white-space: nowrap !important; }
    .topbar { flex-wrap: wrap !important; white-space: normal !important; padding: 12px 16px !important; }
    .page-title { font-size: 15px !important; }
    .page { padding: 16px !important; }
}
@media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { animation-duration: .01ms !important; animation-iteration-count: 1 !important; transition-duration: .01ms !important; scroll-behavior: auto !important; }
}

/* ── 页面内部卡片 ── */
.card-panel {
    background: var(--card) !important;
    border: 1px solid var(--line) !important;
    border-radius: var(--radius) !important;
    padding: 18px 20px !important;
    box-shadow: var(--shadow);
}
.card-panel .card-header { margin: 0 0 12px; }
.card-panel .card-header:not(:first-child) { margin-top: 16px; }
.card-note { color: var(--muted); font-size: 12px; margin-top: 8px; }
.card-sub { font-size: 12px; color: var(--muted); font-weight: 400; margin-left: 6px; }
.card-panel .chatbot, .card-panel .output-panel, .card-panel .report-preview { box-shadow: none; }
/* ── 数据工作台：左右等高布局 ── */
.stack { gap: 14px !important; }
.panel-scroll {
    max-height: 560px; overflow-y: auto; padding-right: 6px;
}
.panel-scroll::-webkit-scrollbar { width: 6px; }
.panel-scroll::-webkit-scrollbar-thumb { background: #d7dfec; border-radius: 6px; }
/* ── 步骤2 卡片与左列等高 ── */
.data-row { align-items: stretch !important; }
.data-row > div { align-self: stretch; }
.col-steps2 { display: flex; flex-direction: column; height: 100%; }
.col-steps2 .panel-scroll { flex: 1 1 auto; max-height: none; min-height: 260px; }
/* ── 报告中心 ── */
.report-row { align-items: flex-start !important; }
.col-report-preview .report-preview { min-height: 520px; max-height: 780px; }
.card-divider { height: 1px; background: var(--line); margin: 14px 0 10px; }

/* ── 数据导入（对齐原型） ── */
.page-sub { font-size: 13px; color: var(--muted); margin: 2px 0 16px; }
.two-col { display: grid; grid-template-columns: 1.4fr 1fr; gap: 16px; margin-bottom: 16px; align-items: stretch; }
.two-col > .card { margin-bottom: 0 !important; height: 100%; }
.upload-hint { text-align: center; color: var(--ink-2); font-size: 13px; margin: 4px 0 8px; }
.upload-hint small { display: block; color: var(--muted); font-size: 11.5px; margin-top: 4px; }
.upload-file { border: 2px dashed #c9d6ef !important; border-radius: 14px !important;
  background: linear-gradient(180deg, #fbfdff, #f3f7ff) !important; min-height: 150px; padding: 8px !important; }
.upload-file .wrap { min-height: 120px; }
.upload-file label { background: transparent !important; }
.dataset-card .ds-row { display: flex; justify-content: space-between; padding: 9px 0;
  border-bottom: 1px dashed #eef2f8; font-size: 12.5px; }
.dataset-card .ds-row:last-child { border-bottom: 0; }
.dataset-card .ds-row span:first-child { color: var(--muted); }
.dataset-card .ds-row span:last-child { font-weight: 700; }
.stat-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-bottom: 16px; }
.stat { background: var(--card); border: 1px solid var(--line); border-radius: 14px;
  padding: 15px 16px; box-shadow: var(--shadow-sm); }
.stat .k { font-size: 12px; color: var(--ink-2); font-weight: 600; }
.stat .v { font-size: 21px; font-weight: 800; margin-top: 7px; font-variant-numeric: tabular-nums; }
.stat .s { font-size: 11px; color: var(--muted); margin-top: 4px; }
.tag { display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 11px; font-weight: 600; margin-left: 6px; }
.tag.ok { background: #e8f8f1; color: #0b8a5f; }
.tag.warn { background: #fff5e6; color: #b26a00; }
.tag.no { background: #fdecec; color: #c0392b; }
.mapping-table { font-size: 12.5px; }
.map-actions { gap: 10px; margin-top: 12px; }

/* ── 智能问数（对齐原型） ── */
.chat-wrap { display: grid !important; grid-template-columns: minmax(0, 1fr) 300px; gap: 16px; align-items: start; }
.chat-panel { min-height: 420px; }
.chat-head { justify-content: space-between; }
.chat-head .chat-note { margin-left: auto; font-size: 12px; color: var(--muted); font-weight: 400; }
.chat-body { display: flex; flex-direction: column; gap: 14px; min-height: 280px; max-height: 470px;
  overflow-y: auto; padding: 6px 2px 12px; }
.chat-body::-webkit-scrollbar { width: 6px; }
.chat-body::-webkit-scrollbar-thumb { background: #d7dfec; border-radius: 6px; }
.bubble { display: flex; gap: 10px; max-width: 88%; }
.bubble .avatar { width: 30px; height: 30px; border-radius: 9px; flex: 0 0 30px; display: grid;
  place-items: center; font-size: 12px; font-weight: 700; }
.bubble.user { margin-left: auto; flex-direction: row-reverse; }
.bubble.user .avatar { background: linear-gradient(135deg, var(--brand), var(--brand-2)); color: #fff; }
.bubble.bot .avatar { background: #eef3ff; color: #1d4ed8; }
.bubble .msg { background: #f4f7fc; border: 1px solid var(--line); border-radius: 13px;
  padding: 10px 13px; font-size: 13px; line-height: 1.65; color: var(--ink); word-break: break-word; }
.bubble.user .msg { background: linear-gradient(135deg, #e7f0ff, #d9e7ff); color: #17356b; border-color: #c9dcff; }
.bubble.bot .msg b { color: #1d4ed8; }
.bubble .msg p { margin: 0 0 6px; }
.bubble .msg p:last-child { margin-bottom: 0; }
.bubble .msg ul, .bubble .msg ol { margin: 4px 0 6px 18px; padding: 0; }
.bubble .msg li { margin: 2px 0; }
.bubble .msg code { background: rgba(15,23,42,.06); border-radius: 5px; padding: 1px 5px; font-size: 12px; }
.bubble .msg table { border-collapse: collapse; margin: 6px 0; font-size: 12px; }
.bubble .msg th, .bubble .msg td { border: 1px solid var(--line); padding: 4px 8px; }
.bubble .msg img { display: block; max-width: 100% !important; max-height: 300px !important;
  width: auto !important; height: auto !important; object-fit: contain; margin: 10px auto;
  border: 1px solid var(--line); border-radius: 10px; background: #fff; }
.chat-input { gap: 10px; padding-top: 12px; border-top: 1px solid var(--line); align-items: center; }
.chat-input .chat-text textarea, .chat-input .chat-text input {
  padding: 10px 13px !important; border-radius: 11px !important; border: 1px solid var(--line) !important;
  background: #fbfdff !important; font-size: 13px !important; }
.chat-input .chat-send { min-width: 84px; }
.side-note { font-size: 11px; color: var(--muted); margin-top: 10px; line-height: 1.6; }
button.quick-clear { margin-top: 10px !important; width: 100% !important; font-size: 12px !important; }
"""


# ═══════════════════════════════════════════════════════════
# 界面构建
# ═══════════════════════════════════════════════════════════

PAGE_KEYS = ["overview", "data", "chat", "reports"]
PAGE_LABELS = {
    "overview": "经营总览", "data": "数据导入", "chat": "智能对话",
    "reports": "报告中心",
}


def switch_page(target):
    """导航：更新标题 + 按钮选中态 + 页面可见性"""
    title = f'<div class="page-title">{PAGE_LABELS[target]}</div>'
    btn_updates = []
    for key in PAGE_KEYS:
        btn_updates.append(gr.update(variant="primary" if key == target else "secondary",
                                     elem_classes="nav-btn" + (" selected" if key == target else "")))
    page_updates = [gr.update(visible=(key == target)) for key in PAGE_KEYS]
    return [title] + btn_updates + page_updates


def build_ui():
    # 构建时直接算出首屏数据，打开即可看到完整看板
    _initial = refresh_visualization()
    _init_rows, _init_info, _init_stats, _init_summary = _initial_dataset_state()

    with gr.Blocks(title="电商数据分析平台") as app:
        with gr.Row(elem_classes="app-shell"):
            # ══ 左侧栏 ══
            with gr.Column(scale=0, min_width=0, elem_classes="nav-col"):
                gr.HTML('<div class="brand"><span class="logo">' + ico("chart", "#ffffff", 16) +
                        '</span><span>电商数据分析平台</span></div>')
                nav_buttons = {}
                for key in ("overview", "data", "chat", "reports"):
                    nav_buttons[key] = gr.Button(
                        PAGE_LABELS[key], variant="primary" if key == "overview" else "secondary",
                        elem_classes="nav-btn" + (" selected" if key == "overview" else ""),
                    )
                gr.HTML('<div class="sidebar-foot">本地运行 · 数据不出端<br>ECharts · Gradio 6</div>')

            # ══ 主内容区 ══
            with gr.Column(scale=1, elem_classes="main-col"):
                with gr.Row(elem_classes="topbar"):
                    page_title = gr.HTML('<div class="page-title">经营总览</div>')
                    gr.HTML('<span class="spacer"></span>')
                    gr.HTML('<span class="topbar-label">当前数据源</span>')
                    header_source = gr.HTML(source_chip())
                    gr.HTML('<span class="topbar-note">本地运行 · 数据不出端</span>')

                # ── 经营总览（ECharts 看板）──
                with gr.Column(visible=True, elem_classes="page") as page_overview:
                    with gr.Row():
                        ov_refresh = gr.Button("刷新图表", variant="secondary", scale=0,
                                               elem_classes="ic-refresh")
                    ov_dashboard = gr.HTML(
                        value=_initial,
                        html_template=OVD_MARKUP,
                        css_template=OVD_CSS,
                        js_on_load=OVD_JS,
                        apply_default_css=False,
                        container=False,
                        padding=False,
                        elem_classes="ovd-component",
                    )

                # ── 数据工作台 ──
                with gr.Column(visible=False, elem_classes="page") as page_data:
                    gr.HTML('<div class="page-sub">上传 CSV，自动识别字段并映射到标准模型；仅「下单日期」与「销售额」为必填字段。</div>')
                    with gr.Row(elem_classes="two-col"):
                        with gr.Column(scale=14, elem_classes="card"):
                            gr.HTML('<div class="card-header">' + ico("upload", "#10b981", 15) +
                                    '上传数据文件<span class="card-sub">支持 .csv</span></div>')
                            gr.HTML('<div class="upload-hint">拖拽文件到此处，或点击选择'
                                    '<small>单文件 ≤ 50 MB · 自动识别 UTF-8 / GBK 编码</small></div>')
                            file_input = gr.File(file_types=[".csv"], type="filepath",
                                                 show_label=False, elem_classes="upload-file")
                        with gr.Column(scale=10, elem_classes="card dataset-card"):
                            gr.HTML('<div class="card-header">' + ico("layers", "#0f172a", 15) +
                                    '当前数据集<span class="tag ok">已载入</span></div>')
                            dataset_info = gr.HTML(_init_info)
                    quality_stats = gr.HTML(_init_stats)
                    with gr.Column(elem_classes="card"):
                        gr.HTML('<div class="card-header">' + ico("doc", "#0f172a", 15) +
                                '字段映射<span class="card-sub">原始列 → 标准字段（可编辑）</span></div>')
                        map_summary = gr.Markdown(_init_summary)
                        mapping_table = gr.Dataframe(
                            value=_init_rows,
                            headers=["原始列名", "标准字段", "状态"],
                            datatype=["str", "str", "str"],
                            interactive=True, wrap=True, show_label=False,
                            elem_classes="mapping-table",
                        )
                        with gr.Row(elem_classes="map-actions"):
                            apply_btn = gr.Button("应用映射", variant="secondary", elem_classes="secondary", scale=0)
                            reset_btn = gr.Button("重新载入", variant="secondary", elem_classes="secondary", scale=0)
                        map_status = gr.Markdown("")
                    with gr.Column(elem_classes="card"):
                        gr.HTML('<div class="card-header">' + ico("play", "#1e40af", 15) +
                                '生成分析结果<span class="card-sub">清洗 · RFM 分群 · 训练预测模型，约 1 分钟</span></div>')
                        with gr.Row():
                            run_btn = gr.Button("生成分析结果", variant="primary", elem_classes="primary ic-play", scale=2)
                        pipeline_status = gr.Markdown("")
                    with gr.Column(elem_classes="card"):
                        gr.HTML('<div class="card-header">' + ico("chart", "#0f172a", 15) + '分析结果与日志</div>')
                        pipeline_output = gr.Markdown(
                            "<div style='color:#64748b;padding:20px;text-align:center;'>生成分析结果后，这里显示产出摘要与执行日志</div>",
                            elem_classes="output-panel",
                        )

                with gr.Column(visible=False, elem_classes="page") as page_chat:
                    gr.HTML('<div class="page-sub">用自然语言提问，自动生成 SQL / 分析结果；基于当前数据集</div>')
                    with gr.Row(elem_classes="chat-wrap"):
                        with gr.Column(elem_classes="card-panel chat-panel"):
                            gr.HTML('<div class="card-header chat-head">对话'
                                    '<span class="chat-note">数据就绪 · 基于当前数据集</span></div>')
                            chat_state = gr.State([])
                            chat_view = gr.HTML(
                                _chat_bubbles_html([]),
                                elem_classes="chat-view",
                                container=False, padding=False, js_on_load=CHAT_JS,
                            )
                            with gr.Row(elem_classes="chat-input"):
                                msg_input = gr.Textbox(
                                    placeholder="输入问题，例如：本月 GMV 是多少？",
                                    show_label=False, container=False, scale=8,
                                    elem_classes="chat-text",
                                )
                                send_btn = gr.Button("发送", variant="primary", scale=1,
                                                     elem_classes="chat-send")
                            gr.HTML('<div class="side-note">对话会携带上下文，回答由本地智能体生成，数据不出本机。</div>')
                        with gr.Column(elem_classes="card-panel chat-side"):
                            gr.HTML('<div class="card-header">快捷提问</div>')
                            q1 = gr.Button(QUICK_QUESTIONS[0], elem_classes="quick-btn")
                            q2 = gr.Button(QUICK_QUESTIONS[1], elem_classes="quick-btn")
                            q3 = gr.Button(QUICK_QUESTIONS[2], elem_classes="quick-btn")
                            q4 = gr.Button(QUICK_QUESTIONS[3], elem_classes="quick-btn")
                            q5 = gr.Button(QUICK_QUESTIONS[4], elem_classes="quick-btn")
                            clear_btn = gr.Button("清空对话", variant="secondary", elem_classes="quick-clear")

                # ── 报告中心 ──
                with gr.Column(visible=False, elem_classes="page") as page_reports:
                    gr.HTML('<div class="page-hint">选择章节后一键生成综合分析报告，输出 PDF（优先）/ Markdown / HTML，报告绑定当前数据集。</div>')
                    with gr.Row(elem_classes="report-row"):
                        with gr.Column(scale=1, elem_classes="stack"):
                            with gr.Column(elem_classes="card-panel"):
                                gr.HTML('<div class="card-header">' + ico("doc", "#0f172a", 15) +
                                        '报告章节 <span class="card-sub">至少选择一项</span></div>')
                                with gr.Row():
                                    chk_overview = gr.Checkbox(label="数据概览", value=True)
                                    chk_customer = gr.Checkbox(label="客户分析 (RFM)", value=True)
                                with gr.Row():
                                    chk_sales = gr.Checkbox(label="销售分析", value=True)
                                    chk_models = gr.Checkbox(label="模型结果", value=True)
                                with gr.Row():
                                    chk_features = gr.Checkbox(label="特征洞察", value=True)
                                    chk_insights = gr.Checkbox(label="AI 业务建议", value=True)
                                gr.HTML('<div class="card-divider"></div>')
                                chk_use_llm = gr.Checkbox(label="使用 AI 生成报告叙事", value=True)
                                report_btn = gr.Button("生成报告", variant="primary", elem_classes="primary ic-play")
                                report_status = gr.Markdown("")
                            with gr.Column(elem_classes="card-panel"):
                                gr.HTML('<div class="card-header">' + ico("download", "#0f172a", 15) +
                                        '下载文件 <span class="card-sub">生成后出现</span></div>')
                                report_pdf = gr.File(label="PDF 报告")
                                report_md = gr.File(label="Markdown 源文件")
                        with gr.Column(scale=2, elem_classes="card-panel col-report-preview"):
                            gr.HTML('<div class="card-header">' + ico("eye", "#0f172a", 15) +
                                    '报告预览 <span class="card-sub">生成后可在卡片内滚动查看</span></div>')
                            report_preview = gr.HTML(
                                '<div style="color:#64748b;padding:40px;text-align:center;">' +
                                '<div style="margin-bottom:14px;">' + ico("doc", "#94a3b8", 44) + '</div>' +
                                '点击左侧「生成报告」按钮开始</div>',
                                elem_classes="report-preview",
                            )

        # ══ 事件绑定（统一放在组件定义之后）══
        overview_outputs = [ov_dashboard]
        page_map = {
            "overview": page_overview, "data": page_data, "chat": page_chat,
            "reports": page_reports,
        }
        for key, btn in nav_buttons.items():
            btn.click(
                lambda target=key: switch_page(target),
                None,
                [page_title] + [nav_buttons[k] for k in PAGE_KEYS] + [page_map[k] for k in PAGE_KEYS],
            )

        file_input.change(
            on_file_upload, file_input,
            [mapping_table, dataset_info, quality_stats, map_summary],
        )
        apply_btn.click(apply_mapping, [file_input, mapping_table], [mapping_table, map_status])
        run_btn.click(
            run_from_table, [file_input, mapping_table],
            [pipeline_output, pipeline_status, header_source],
        ).then(refresh_visualization, None, overview_outputs).then(
            _initial_dataset_state, None,
            [mapping_table, dataset_info, quality_stats, map_summary],
        )
        reset_btn.click(
            reset_all, None,
            [pipeline_output, pipeline_status, header_source,
             dataset_info, quality_stats, mapping_table, map_summary],
        ).then(refresh_visualization, None, overview_outputs)
        ov_refresh.click(refresh_visualization, None, overview_outputs)

        send_btn.click(chat_step, [msg_input, chat_state], [chat_view, chat_state, msg_input])
        msg_input.submit(chat_step, [msg_input, chat_state], [chat_view, chat_state, msg_input])
        clear_btn.click(clear_chat_step, None, [chat_view, chat_state, msg_input])
        for _btn, _q in zip([q1, q2, q3, q4, q5], QUICK_QUESTIONS):
            _btn.click(lambda _history, _question=_q: chat_step(_question, _history),
                       [chat_state], [chat_view, chat_state, msg_input])

        report_btn.click(
            generate_report,
            [chk_overview, chk_customer, chk_sales, chk_models, chk_features,
             chk_insights, chk_use_llm],
            [report_preview, report_pdf, report_md, report_status],
        )

    return app


if __name__ == "__main__":
    app = build_ui()
    print("\n" + "=" * 60)
    print("  商务智能分析平台 已启动")
    print("  请手动打开浏览器访问: http://127.0.0.1:7862")
    print("=" * 60 + "\n")
    app.launch(
        server_name="127.0.0.1",
        server_port=7862,
        inbrowser=False,
        share=False,
        css=CSS_THEME,
    )

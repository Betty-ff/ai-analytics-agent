"""
Gradio 网页界面 v3 — 商务智能 AI 助手（完整版）
新增: 📊 可视化面板 + 📄 报告生成（PDF 优先）
启动: python gradio_app_v3.py
端口: 7862
"""
import sys
import io
import os
import json
import traceback

# Windows GBK 编码处理
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, '.')

import gradio as gr
import pandas as pd

from agent import create_my_agent
from automl_module import automl_compare, run_automl_regression, run_automl_classification
from multimodal_module import cross_modal_analysis
from auto_pipeline import detect_columns_report, detect_columns, run_full_pipeline, pipeline_summary
from config import AUTOML_TIME_BUDGET, DYNAMIC_DATA_DIR
from visualization_module import generate_all_charts
from report_module import generate_full_report, REPORT_SECTIONS
import tools
import config

# ═══════════════════════════════════════════════════════════
# 全局状态
# ═══════════════════════════════════════════════════════════

_current_data_label = "📦 默认数据（中期产出）"

QUICK_QUESTIONS = [
    "帮我看看客户分群情况，高价值客户占比多少？",
    "哪些特征对销售额影响最大？哪些品类退货率最高？",
    "帮我预测最近的订单销售额",
    "运行 AutoML 自动建模对比",
]


# ═══════════════════════════════════════════════════════════
# Tab 1: 智能对话
# ═══════════════════════════════════════════════════════════

def chat_with_agent(message, history):
    if not message or not message.strip():
        return "", history

    agent = create_my_agent()
    messages = [{"role": "user", "content": message}]

    try:
        result = agent.invoke({"messages": messages})
        msgs = result.get("messages", [])
        answer = ""
        for msg in reversed(msgs):
            if hasattr(msg, 'content') and msg.type == 'ai' and msg.content:
                answer = msg.content
                break
        if not answer and msgs:
            answer = str(msgs[-1].content)
    except Exception as e:
        answer = f"错误: {str(e)}"

    history.append({"role": "user", "content": message})
    history.append({"role": "assistant", "content": answer})
    return "", history


def clear_chat():
    return []


# ═══════════════════════════════════════════════════════════
# Tab 3: AutoML
# ═══════════════════════════════════════════════════════════

def run_automl(time_budget):
    if time_budget < 10:
        return "时间预算至少 10 秒", "", ""

    try:
        reg = run_automl_regression(time_budget=int(time_budget))
        reg_result = f"""| 指标 | 值 |
|------|-----|
| 最优模型 | {reg['best_model']} |
| R² | {reg['r2']:.4f} |
| RMSE | {reg['rmse']:.2f} |
| MAE | {reg['mae']:.2f} |
| 训练耗时 | {reg['training_time']:.1f}s |"""
    except Exception as e:
        reg_result = f"回归训练失败: {e}"

    try:
        cls = run_automl_classification(time_budget=int(time_budget))
        cls_result = f"""| 指标 | 值 |
|------|-----|
| 最优模型 | {cls['best_model']} |
| Accuracy | {cls['accuracy']:.4f} |
| AUC | {cls['auc']:.4f} |
| 训练耗时 | {cls['training_time']:.1f}s |"""
    except Exception as e:
        cls_result = f"分类训练失败: {e}"

    summary = f"""
## AutoML 训练完成 (时间预算: {int(time_budget)}s)

两个任务均自动对比了 LightGBM / XGBoost / RandomForest / ExtraTrees / SGD 等模型。
    """.strip()

    return summary, reg_result, cls_result


# ═══════════════════════════════════════════════════════════
# Tab 4: 多模态
# ═══════════════════════════════════════════════════════════

def run_multimodal(image, category):
    if image is None:
        return "请先上传一张商品图片"

    temp_path = "temp_upload_v3.jpg"
    from PIL import Image
    if isinstance(image, str):
        temp_path = image
    else:
        img = Image.fromarray(image)
        img.save(temp_path)

    category_val = category.strip() if category and category.strip() else None

    try:
        report = cross_modal_analysis(temp_path, category=category_val)
        return report
    except Exception as e:
        return f"分析失败: {e}"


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


def on_file_upload(file):
    if file is None:
        return "", "", "", "", "", "", "尚未上传文件", ""

    try:
        enc = _detect_encoding(file.name)
        if enc is None:
            return "", "", "", "", "", "", "❌ 无法识别文件编码，请转换为 UTF-8 后重试", ""

        df_sample = pd.read_csv(file.name, encoding=enc, nrows=100)
        # 统计文件真实总行数（不含表头）
        with open(file.name, "r", encoding=enc) as f:
            total_rows = sum(1 for _ in f) - 1
        report = detect_columns_report(df_sample, total_rows=total_rows)
        mapping = detect_columns(df_sample)

        order_id = mapping.get("order_id", "")
        customer_id = mapping.get("customer_id", "")
        amount = mapping.get("total_amount", "")
        date_col = mapping.get("order_date", "")
        category = mapping.get("category", "")
        returned = mapping.get("returned", "")

        return (
            order_id or "", customer_id or "", amount or "",
            date_col or "", category or "", returned or "",
            report,
            f"✅ 已识别 {len([v for v in mapping.values() if v])} 个关键列",
        )
    except Exception as e:
        return "", "", "", "", "", "", f"❌ 读取失败: {e}", ""


def run_pipeline(file, order_id, customer_id, amount_col, date_col,
                 category_col, returned_col, time_budget):
    global _current_data_label

    if file is None:
        return "❌ 请先上传 CSV 文件", ""

    if not amount_col or not amount_col.strip():
        return "❌ 请至少指定「销售金额」列", ""
    if not date_col or not date_col.strip():
        return "❌ 请至少指定「订单日期」列", ""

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

    def progress_callback(msg):
        progress_lines.append(msg)

    try:
        progress_callback("🚀 开始全流程分析...")
        progress_callback(f"文件: {os.path.basename(file.name)}")

        import auto_pipeline as ap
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
                output_dir=DYNAMIC_DATA_DIR,
                time_budget=int(time_budget),
                progress_callback=progress_callback,
            )
        finally:
            ap.detect_columns = original_detect

        tools.reload_from_dir(DYNAMIC_DATA_DIR)
        _current_data_label = f"📂 {os.path.basename(file.name)}"

        summary = pipeline_summary(results)
        status = f"✅ 分析完成 | 数据源: {_current_data_label}"
        progress_text = "\n".join(progress_lines)

        return f"{summary}\n\n---\n### 📝 执行日志\n```\n{progress_text}\n```", status

    except Exception as e:
        progress_text = "\n".join(progress_lines)
        return f"❌ 分析失败: {e}\n\n---\n### 📝 执行日志\n```\n{progress_text}\n```\n\n```\n{traceback.format_exc()}\n```", ""


def reset_data():
    global _current_data_label
    tools.reload_from_dir(reset=True)
    _current_data_label = "📦 默认数据（中期产出）"
    return "✅ 已恢复为默认数据", _current_data_label


# ═══════════════════════════════════════════════════════════
# Tab: 可视化面板 (新增)
# ═══════════════════════════════════════════════════════════

def refresh_visualization():
    """刷新所有可视化图表"""
    try:
        charts = generate_all_charts(data_dir=DYNAMIC_DATA_DIR)
        return (
            charts["overview_html"],
            charts["sales_trend"] if charts["has_data"] else _empty_chart("销售额趋势"),
            charts["category_pie"] if charts["has_data"] else _empty_chart("品类销售占比"),
            charts["region_bar"] if charts["has_data"] else _empty_chart("地区销售分析"),
            charts["rfm_scatter"] if charts["has_data"] else _empty_chart("RFM 客户分群"),
            charts["return_rate"] if charts["has_data"] else _empty_chart("退货率分析"),
            charts["feature_importance"] if charts["has_data"] else _empty_chart("特征重要性"),
            charts["profit"] if charts["has_data"] else _empty_chart("利润分析"),
            f"✅ 图表已刷新 · 数据源: {_current_data_label} · {pd.Timestamp.now().strftime('%H:%M:%S')}",
        )
    except Exception as e:
        empty = _empty_chart("加载失败")
        empty_html = f"""<div style="text-align:center;color:#ea4335;padding:40px;">
        加载失败: {e}<br>请先在「数据导入」标签页上传并处理 CSV 文件。
        </div>"""
        return (empty_html, empty, empty, empty, empty, empty, empty, empty,
                f"❌ 加载失败: {e}")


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
                None, None, "❌ 未选择章节")

    progress_lines = []

    def progress_cb(msg):
        progress_lines.append(msg)

    try:
        result = generate_full_report(
            data_dir=DYNAMIC_DATA_DIR,
            sections=selected,
            use_llm=use_llm,
            progress_callback=progress_cb,
        )

        html_preview = result["html"]
        pdf_path = result.get("pdf_path")
        md_path = result.get("markdown_path")
        progress_text = "\n".join(progress_lines)

        status = f"✅ 报告生成完成 · {pd.Timestamp.now().strftime('%H:%M:%S')}\n\n```\n{progress_text}\n```"

        return html_preview, pdf_path, md_path, status

    except Exception as e:
        error_html = f"""<div style="color:#ea4335;padding:40px;text-align:center;">
        <h3>报告生成失败</h3>
        <p>{e}</p>
        <pre style="text-align:left;font-size:11px;">{traceback.format_exc()}</pre>
        </div>"""
        return error_html, None, None, f"❌ 失败: {e}"


# ═══════════════════════════════════════════════════════════
# CSS 主题（从 v2 继承 + 扩展）
# ═══════════════════════════════════════════════════════════

CSS_THEME = """
    /* ===== 全局 ===== */
    .gradio-container {
        max-width: 1300px !important;
        margin: 0 auto !important;
        font-family: 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', system-ui, sans-serif !important;
    }
    body {
        background: #f5f6fa !important;
    }
    footer { display: none !important; }

    /* ===== 头部 ===== */
    .app-header {
        background: linear-gradient(135deg, #1a1a2e 0%, #16213e 50%, #0f3460 100%);
        border-radius: 16px;
        padding: 32px 40px;
        margin-bottom: 24px;
        position: relative;
        overflow: hidden;
    }
    .app-header::before {
        content: '';
        position: absolute;
        top: -60px; right: -60px;
        width: 200px; height: 200px;
        background: rgba(255,255,255,0.03);
        border-radius: 50%;
    }
    .app-header::after {
        content: '';
        position: absolute;
        bottom: -40px; left: 30%;
        width: 160px; height: 160px;
        background: rgba(255,255,255,0.02);
        border-radius: 50%;
    }
    .app-header h1 {
        font-size: 28px !important;
        font-weight: 700 !important;
        color: #ffffff !important;
        margin: 0 0 8px 0 !important;
        letter-spacing: -0.5px !important;
        position: relative;
        z-index: 1;
    }
    .app-header .subtitle {
        font-size: 14px !important;
        color: rgba(255,255,255,0.6) !important;
        margin: 0 !important;
        font-weight: 400 !important;
        position: relative;
        z-index: 1;
    }
    .app-header .badge-row {
        margin-top: 14px;
        display: flex;
        gap: 10px;
        flex-wrap: wrap;
        position: relative;
        z-index: 1;
    }
    .app-header .badge {
        display: inline-block;
        padding: 4px 12px;
        border-radius: 20px;
        font-size: 12px;
        font-weight: 500;
        background: rgba(255,255,255,0.1);
        color: rgba(255,255,255,0.8);
        backdrop-filter: blur(4px);
    }
    .app-header .badge.active-data {
        background: rgba(76, 175, 80, 0.25);
        color: #81c784;
    }
    .app-header .badge.new-feature {
        background: rgba(255, 152, 0, 0.25);
        color: #ffb74d;
    }

    /* ===== 数据状态条 ===== */
    .data-bar {
        background: #ffffff;
        border: 1px solid #e8ecf1;
        border-radius: 12px;
        padding: 12px 20px;
        margin-bottom: 20px;
        display: flex;
        align-items: center;
        gap: 10px;
        font-size: 14px;
        color: #5a6475;
        box-shadow: 0 1px 3px rgba(0,0,0,0.04);
    }
    .data-bar .dot {
        width: 8px; height: 8px;
        border-radius: 50%;
        background: #4caf50;
        flex-shrink: 0;
    }
    .data-bar .dot.default {
        background: #ff9800;
    }

    /* ===== 标签页 ===== */
    .tabs > .tab-nav > button {
        font-size: 14px !important;
        font-weight: 500 !important;
        padding: 12px 24px !important;
        border-radius: 10px 10px 0 0 !important;
        transition: all 0.2s !important;
    }
    .tabs > .tab-nav > button.selected {
        background: #ffffff !important;
        color: #1a73e8 !important;
        border-bottom: 2px solid #1a73e8 !important;
    }

    /* ===== 卡片容器 ===== */
    .card {
        background: #ffffff;
        border-radius: 12px;
        padding: 24px;
        margin-bottom: 16px;
        box-shadow: 0 1px 4px rgba(0,0,0,0.06);
        border: 1px solid #edf0f5;
    }
    .card-header {
        font-size: 15px;
        font-weight: 600;
        color: #1a1a2e;
        margin-bottom: 16px;
        padding-bottom: 12px;
        border-bottom: 1px solid #f0f2f6;
    }

    /* ===== 按钮 ===== */
    button.primary {
        background: linear-gradient(135deg, #1a73e8, #1557b0) !important;
        border: none !important;
        font-weight: 600 !important;
        font-size: 14px !important;
        padding: 10px 24px !important;
        border-radius: 8px !important;
        transition: all 0.2s !important;
        box-shadow: 0 2px 8px rgba(26,115,232,0.25) !important;
    }
    button.primary:hover {
        transform: translateY(-1px);
        box-shadow: 0 4px 16px rgba(26,115,232,0.35) !important;
    }
    button.secondary {
        background: #ffffff !important;
        border: 1px solid #d0d5dd !important;
        color: #344054 !important;
        font-weight: 500 !important;
        border-radius: 8px !important;
        transition: all 0.2s !important;
    }
    button.secondary:hover {
        background: #f9fafb !important;
        border-color: #9aa5b4 !important;
    }
    .quick-btn {
        width: 100% !important;
        margin: 3px 0 !important;
        border-radius: 8px !important;
        font-weight: 500 !important;
        font-size: 13px !important;
        text-align: left !important;
        padding: 10px 14px !important;
        background: #f8f9fb !important;
        border: 1px solid #edf0f5 !important;
        transition: all 0.15s !important;
    }
    .quick-btn:hover {
        background: #eef2ff !important;
        border-color: #1a73e8 !important;
        color: #1a73e8 !important;
    }

    /* ===== 输入框 ===== */
    input[type="text"], textarea, .file-preview {
        border-radius: 8px !important;
        border: 1px solid #d0d5dd !important;
        padding: 10px 14px !important;
        font-size: 14px !important;
        transition: border-color 0.2s !important;
    }
    input[type="text"]:focus, textarea:focus {
        border-color: #1a73e8 !important;
        box-shadow: 0 0 0 3px rgba(26,115,232,0.1) !important;
    }

    /* ===== Chatbot ===== */
    .chatbot {
        border-radius: 12px !important;
        border: 1px solid #edf0f5 !important;
        background: #fafbfc !important;
        min-height: 480px !important;
        height: 480px !important;
    }
    .chatbot .message.bot {
        background: #ffffff !important;
        border: 1px solid #edf0f5 !important;
        border-radius: 12px !important;
    }
    .chatbot .message.user {
        background: #1a73e8 !important;
        border-radius: 12px !important;
    }

    /* ===== 结果面板 ===== */
    .output-panel {
        background: #fafbfc;
        border: 1px solid #edf0f5;
        border-radius: 12px;
        padding: 20px;
        max-height: 600px;
        overflow-y: auto;
    }
    .output-panel h1 { font-size: 20px !important; margin-top: 0 !important; }
    .output-panel h2 { font-size: 16px !important; }
    .output-panel table {
        width: 100%;
        border-collapse: collapse;
        font-size: 13px;
    }
    .output-panel th {
        background: #f0f4ff;
        padding: 8px 12px;
        text-align: left;
        font-weight: 600;
        color: #1a1a2e;
    }
    .output-panel td {
        padding: 8px 12px;
        border-bottom: 1px solid #f0f2f6;
    }

    /* ===== 拖拽上传区 ===== */
    .file-preview {
        border: 2px dashed #d0d5dd !important;
        border-radius: 12px !important;
        padding: 28px !important;
        text-align: center !important;
        background: #fafbfd !important;
        transition: all 0.2s !important;
    }
    .file-preview:hover {
        border-color: #1a73e8 !important;
        background: #f8f9ff !important;
    }

    /* ===== 滑块 ===== */
    input[type="range"] {
        accent-color: #1a73e8 !important;
    }

    /* ===== 分隔线 ===== */
    hr {
        border: none !important;
        border-top: 1px solid #edf0f5 !important;
        margin: 20px 0 !important;
    }

    /* ===== 能力标签 ===== */
    .cap-tag {
        display: inline-block;
        padding: 3px 10px;
        border-radius: 6px;
        font-size: 12px;
        background: #eef2ff;
        color: #1a73e8;
        margin: 2px;
    }

    /* ===== 可视化面板专用 ===== */
    .viz-refresh-bar {
        display: flex;
        align-items: center;
        justify-content: space-between;
        background: #fff;
        border-radius: 10px;
        padding: 10px 20px;
        margin-bottom: 16px;
        box-shadow: 0 1px 3px rgba(0,0,0,0.04);
        border: 1px solid #edf0f5;
    }
    .viz-status {
        font-size: 12px;
        color: #9aa5b4;
    }
    .viz-status.ok {
        color: #34a853;
    }

    /* ===== 报告预览 ===== */
    .report-preview {
        border: 1px solid #edf0f5;
        border-radius: 12px;
        background: #f5f6fa;
        min-height: 500px;
        max-height: 700px;
        overflow-y: auto;
        overflow-x: hidden;
        width: 100%;
    }
    .report-preview > div {
        max-width: 100%;
    }
    .report-preview img {
        max-width: 100% !important;
        height: auto !important;
    }

    /* ===== 报告章节勾选框行 ===== */
    .section-checks {
        display: flex;
        flex-wrap: wrap;
        gap: 16px;
        padding: 12px 0;
    }
    """

# ═══════════════════════════════════════════════════════════
# 界面构建
# ═══════════════════════════════════════════════════════════

def build_ui():
    with gr.Blocks(title="商务智能 AI 助手 v3", head="") as app:
        # ── 头部 ──
        gr.HTML(f"""
        <div class="app-header">
            <h1>🧠 商务智能 AI 助手 <span style="font-size:14px;font-weight:400;opacity:0.7;">v3.0</span></h1>
            <p class="subtitle">本地 LLM 驱动 · 智能体自动分析 · Power BI 风格可视化 · 一键报告生成 · 数据不出本机</p>
            <div class="badge-row">
                <span class="badge">Ollama + Qwen2.5</span>
                <span class="badge">LangChain Agent</span>
                <span class="badge">FLAML AutoML</span>
                <span class="badge">llava:7b VLM</span>
                <span class="badge new-feature">📊 可视化面板</span>
                <span class="badge new-feature">📄 报告生成</span>
                <span class="badge active-data" id="data-badge">{_current_data_label}</span>
            </div>
        </div>
        """)

        with gr.Tabs(elem_classes="tabs"):
            # ═══════════════════════════════════════════════
            # Tab 0: 数据导入
            # ═══════════════════════════════════════════════
            with gr.Tab("📁 数据导入"):
                gr.Markdown("""
                <div style="font-size:14px;color:#5a6475;margin-bottom:20px;">
                上传任意电商 CSV，系统自动识别列名并完成 <strong>预处理 + RFM 客户分群 + AutoML 模型训练</strong>，
                完成后其他标签页自动切换至新数据。
                </div>
                """)

                with gr.Row(equal_height=True):
                    with gr.Column(scale=5):
                        gr.HTML('<div class="card-header">📤 选择数据文件</div>')
                        file_input = gr.File(file_types=[".csv"], type="filepath", height=80)

                        gr.HTML('<div class="card-header" style="margin-top:16px;">🔧 列名映射 <span style="font-size:12px;color:#9aa5b4;font-weight:400;">— 自动检测，可手动修改</span></div>')
                        with gr.Row():
                            with gr.Column():
                                col_order_id = gr.Textbox(label="订单 ID", placeholder="如 order_id", show_label=True)
                                col_customer_id = gr.Textbox(label="客户 ID", placeholder="如 customer_id", show_label=True)
                                col_date = gr.Textbox(label="📅 订单日期（必填）", placeholder="如 order_date", show_label=True)
                            with gr.Column():
                                col_amount = gr.Textbox(label="💰 销售金额（必填）", placeholder="如 total_amount", show_label=True)
                                col_category = gr.Textbox(label="品类", placeholder="如 category", show_label=True)
                                col_returned = gr.Textbox(label="退货标识", placeholder="如 returned", show_label=True)

                        gr.HTML('<div class="card-header" style="margin-top:16px;">⚙️ 训练参数</div>')
                        with gr.Row():
                            time_slider = gr.Slider(30, 180, value=AUTOML_TIME_BUDGET, step=10, label="AutoML 时间预算（秒）")
                        with gr.Row():
                            run_btn = gr.Button("🚀 开始自动分析", variant="primary", elem_classes="primary")
                            reset_btn = gr.Button("↻ 恢复默认数据", variant="secondary", elem_classes="secondary")

                        pipeline_status = gr.Markdown("")

                    with gr.Column(scale=5):
                        gr.HTML('<div class="card-header">📋 列名识别报告</div>')
                        detect_report = gr.Markdown(
                            "<div style='color:#9aa5b4;padding:20px;text-align:center;'>等待上传 CSV 文件...</div>",
                        )
                        detect_brief = gr.Markdown("")

                        gr.HTML('<div class="card-header" style="margin-top:16px;">📊 分析结果</div>')
                        pipeline_output = gr.Markdown(
                            "<div style='color:#9aa5b4;padding:20px;text-align:center;'>上传 CSV 后在此显示分析结果</div>",
                            elem_classes="output-panel",
                        )

                # 文件上传事件
                file_input.change(
                    on_file_upload, file_input,
                    [col_order_id, col_customer_id, col_amount, col_date,
                     col_category, col_returned, detect_report, detect_brief],
                )
                # 运行管道 → 同时触发状态更新
                run_btn.click(
                    run_pipeline,
                    [file_input, col_order_id, col_customer_id, col_amount, col_date,
                     col_category, col_returned, time_slider],
                    [pipeline_output, pipeline_status],
                )
                reset_btn.click(reset_data, None, [pipeline_output, pipeline_status])

            # ═══════════════════════════════════════════════
            # Tab 1: 可视化面板 (新增)
            # ═══════════════════════════════════════════════
            with gr.Tab("📊 可视化面板"):
                # 刷新栏
                with gr.Row():
                    viz_refresh_btn = gr.Button("🔄 刷新图表", variant="secondary", scale=1)
                    viz_status = gr.Markdown(
                        "📊 等待数据...",
                        elem_classes="viz-status",
                    )

                # 数据概览卡片
                viz_overview = gr.HTML("""<div style="text-align:center;color:#9aa5b4;padding:30px;">
                请先在「📁 数据导入」标签页上传 CSV 文件并完成分析，然后点击刷新按钮。
                </div>""")

                gr.Markdown("---")

                # Row 1: 销售额趋势 (全宽)
                with gr.Row():
                    viz_sales_trend = gr.Plot(label="销售额趋势", scale=1)

                # Row 2: 品类饼图 + 地区柱状图
                with gr.Row(equal_height=True):
                    viz_category_pie = gr.Plot(label="品类销售占比")
                    viz_region_bar = gr.Plot(label="地区销售分析")

                # Row 3: RFM 散点 + 退货率
                with gr.Row(equal_height=True):
                    viz_rfm_scatter = gr.Plot(label="RFM 客户分群")
                    viz_return_rate = gr.Plot(label="退货率分析")

                # Row 4: 特征重要性 + 利润
                with gr.Row(equal_height=True):
                    viz_feature_imp = gr.Plot(label="特征重要性")
                    viz_profit = gr.Plot(label="利润分析")

                # 刷新按钮事件
                viz_refresh_btn.click(
                    refresh_visualization,
                    None,
                    [viz_overview, viz_sales_trend, viz_category_pie, viz_region_bar,
                     viz_rfm_scatter, viz_return_rate, viz_feature_imp, viz_profit,
                     viz_status],
                )

                # 管道完成后自动刷新可视化
                run_btn.click(
                    run_pipeline,
                    [file_input, col_order_id, col_customer_id, col_amount, col_date,
                     col_category, col_returned, time_slider],
                    [pipeline_output, pipeline_status],
                ).then(
                    refresh_visualization,
                    None,
                    [viz_overview, viz_sales_trend, viz_category_pie, viz_region_bar,
                     viz_rfm_scatter, viz_return_rate, viz_feature_imp, viz_profit,
                     viz_status],
                )

            # ═══════════════════════════════════════════════
            # Tab 2: 智能对话
            # ═══════════════════════════════════════════════
            with gr.Tab("💬 智能对话"):
                with gr.Row(equal_height=True):
                    with gr.Column(scale=7):
                        chatbot = gr.Chatbot(show_label=False, elem_classes="chatbot")
                        with gr.Row():
                            msg_input = gr.Textbox(
                                placeholder="输入问题，例如：帮我看看客户分群情况，哪些品类退货率最高？",
                                scale=5, show_label=False, container=False,
                            )
                            send_btn = gr.Button("发送", variant="primary", scale=1, elem_classes="primary")

                    with gr.Column(scale=3):
                        gr.HTML('<div class="card-header">💡 快捷提问</div>')
                        q1 = gr.Button("📊 客户分群情况", elem_classes="quick-btn")
                        q2 = gr.Button("🔑 特征重要度 & 退货率", elem_classes="quick-btn")
                        q3 = gr.Button("💰 预测销售额", elem_classes="quick-btn")
                        q4 = gr.Button("🤖 AutoML 自动建模对比", elem_classes="quick-btn")
                        clear_btn = gr.Button("清空对话", variant="secondary", elem_classes="secondary")
                        gr.HTML("""
                        <div style="margin-top:16px;">
                        <div class="card-header">🛠 分析能力</div>
                        <div style="display:flex;flex-wrap:wrap;gap:6px;">
                            <span class="cap-tag">客户分群 RFM</span>
                            <span class="cap-tag">销售预测 LightGBM</span>
                            <span class="cap-tag">退货分析 XGBoost</span>
                            <span class="cap-tag">特征重要性</span>
                            <span class="cap-tag">AutoML 对比</span>
                        </div>
                        </div>
                        """)

                send_btn.click(chat_with_agent, [msg_input, chatbot], [msg_input, chatbot])
                msg_input.submit(chat_with_agent, [msg_input, chatbot], [msg_input, chatbot])
                clear_btn.click(clear_chat, None, chatbot)

                q1.click(lambda: QUICK_QUESTIONS[0], None, msg_input).then(
                    chat_with_agent, [msg_input, chatbot], [msg_input, chatbot])
                q2.click(lambda: QUICK_QUESTIONS[1], None, msg_input).then(
                    chat_with_agent, [msg_input, chatbot], [msg_input, chatbot])
                q3.click(lambda: QUICK_QUESTIONS[2], None, msg_input).then(
                    chat_with_agent, [msg_input, chatbot], [msg_input, chatbot])
                q4.click(lambda: QUICK_QUESTIONS[3], None, msg_input).then(
                    chat_with_agent, [msg_input, chatbot], [msg_input, chatbot])

            # ═══════════════════════════════════════════════
            # Tab 3: AutoML
            # ═══════════════════════════════════════════════
            with gr.Tab("🤖 AutoML 自动建模"):
                gr.Markdown("""
                <div style="font-size:14px;color:#5a6475;margin-bottom:20px;">
                FLAML 在指定时间内自动对比 <strong>LightGBM / XGBoost / RandomForest / ExtraTrees / SGD</strong>
                等多种模型，自动选出最优方案。
                </div>
                """)

                with gr.Row():
                    with gr.Column(scale=3):
                        time_slider2 = gr.Slider(30, 120, value=AUTOML_TIME_BUDGET, step=10, label="时间预算（秒）")
                    with gr.Column(scale=1):
                        run_btn2 = gr.Button("🚀 开始训练", variant="primary", elem_classes="primary")

                gr.Markdown("---")
                automl_summary = gr.Markdown()

                with gr.Row(equal_height=True):
                    with gr.Column():
                        gr.HTML('<div class="card-header">📈 回归 — 销售金额预测</div>')
                        reg_table = gr.Markdown(
                            "<div style='color:#9aa5b4;padding:12px;text-align:center;'>等待训练...</div>",
                            elem_classes="output-panel",
                        )
                    with gr.Column():
                        gr.HTML('<div class="card-header">📦 分类 — 退货预测</div>')
                        cls_table = gr.Markdown(
                            "<div style='color:#9aa5b4;padding:12px;text-align:center;'>等待训练...</div>",
                            elem_classes="output-panel",
                        )

                run_btn2.click(run_automl, time_slider2, [automl_summary, reg_table, cls_table])

            # ═══════════════════════════════════════════════
            # Tab 4: 多模态分析
            # ═══════════════════════════════════════════════
            with gr.Tab("🖼️ 多模态分析"):
                gr.Markdown("""
                <div style="font-size:14px;color:#5a6475;margin-bottom:20px;">
                上传商品图片 → <strong>llava:7b</strong> 视觉模型识别品类/特征/价格 → 结合销售数据生成跨模态洞察。
                </div>
                """)

                with gr.Row(equal_height=True):
                    with gr.Column(scale=4):
                        image_input = gr.Image(label="上传商品图片", type="numpy", height=320, elem_classes="file-preview")
                        with gr.Row():
                            category_input = gr.Textbox(
                                label="手动指定品类", placeholder="留空则由 VLM 自动识别，如 Fashion",
                                scale=3,
                            )
                            multi_btn = gr.Button("🔍 开始分析", variant="primary", scale=1, elem_classes="primary")
                        gr.Markdown("""
                        <div style="font-size:12px;color:#9aa5b4;margin-top:8px;">
                        支持品类：Fashion · Electronics · Home · Sports · Beauty · Toys · Grocery
                        </div>
                        """)

                    with gr.Column(scale=6):
                        gr.HTML('<div class="card-header">📊 跨模态分析报告</div>')
                        multi_result = gr.Markdown(
                            """<div style="color:#9aa5b4;padding:20px;text-align:center;">
                            等待分析...<br><br>
                            <span style="font-size:13px;">上传一张商品图片，或直接点击「开始分析」查看架构演示</span>
                            </div>""",
                            elem_classes="output-panel",
                        )

                multi_btn.click(run_multimodal, [image_input, category_input], multi_result)

            # ═══════════════════════════════════════════════
            # Tab 5: 报告生成 (新增)
            # ═══════════════════════════════════════════════
            with gr.Tab("📄 报告生成"):
                gr.Markdown("""
                <div style="font-size:14px;color:#5a6475;margin-bottom:20px;">
                一键生成综合分析报告。选择需要包含的章节，系统自动采集数据、生成可视化图表、
                调用 LLM 撰写叙事文本，最终输出 <strong>PDF（优先）/ Markdown / HTML</strong> 格式报告。
                </div>
                """)

                with gr.Row():
                    with gr.Column(scale=3):
                        gr.HTML('<div class="card-header">📑 报告章节</div>')
                        with gr.Row():
                            chk_overview = gr.Checkbox(label="数据概览", value=True, interactive=True)
                            chk_customer = gr.Checkbox(label="客户分析 (RFM)", value=True, interactive=True)
                            chk_sales = gr.Checkbox(label="销售分析", value=True, interactive=True)
                        with gr.Row():
                            chk_models = gr.Checkbox(label="模型结果 (AutoML)", value=True, interactive=True)
                            chk_features = gr.Checkbox(label="特征洞察", value=True, interactive=True)
                            chk_insights = gr.Checkbox(label="AI 业务建议", value=True, interactive=True)

                        gr.HTML('<div class="card-header" style="margin-top:16px;">⚙️ 生成选项</div>')
                        chk_use_llm = gr.Checkbox(label="🤖 使用 LLM 生成叙事（需要 Ollama 运行中）", value=True, interactive=True)

                        gr.Markdown("---")
                        report_btn = gr.Button("🚀 生成报告", variant="primary", elem_classes="primary")
                        report_status = gr.Markdown("")

                    with gr.Column(scale=7):
                        gr.HTML('<div class="card-header">📥 下载文件</div>')
                        with gr.Row():
                            report_pdf = gr.File(label="📄 PDF 报告", visible=True)
                            report_md = gr.File(label="📝 Markdown 报告", visible=True)

                gr.Markdown("---")
                gr.HTML('<div class="card-header" style="margin-top:16px;">👁️ 报告预览</div>')
                report_preview = gr.HTML(
                    """<div style="color:#9aa5b4;padding:40px;text-align:center;">
                    <div style="font-size:48px;margin-bottom:16px;">📄</div>
                    点击「生成报告」按钮开始<br>
                    <span style="font-size:13px;">支持 PDF / Markdown / HTML 三种格式</span>
                    </div>""",
                    elem_classes="report-preview",
                )

                report_btn.click(
                    generate_report,
                    [chk_overview, chk_customer, chk_sales, chk_models, chk_features, chk_insights, chk_use_llm],
                    [report_preview, report_pdf, report_md, report_status],
                )

        # ── 底部 ──
        gr.Markdown("---")
        gr.Markdown("*商务智能综合实习 — 数管 2 班 5 组 | 基于 Ollama + LangChain + FLAML + Plotly | v4-final*")

    return app


# ═══════════════════════════════════════════════════════════
# 启动
# ═══════════════════════════════════════════════════════════

if __name__ == "__main__":
    app = build_ui()
    print("\n" + "=" * 60)
    print("  商务智能 AI 助手 v3.0 已启动")
    print("  请手动打开浏览器访问: http://127.0.0.1:7862")
    print("=" * 60 + "\n")
    app.launch(
        server_name="127.0.0.1",
        server_port=7862,
        inbrowser=False,
        share=False,
        css=CSS_THEME,
    )

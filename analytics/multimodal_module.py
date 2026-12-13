"""
多模态商务分析模块 — 使用 Qwen-VL 分析商品图片，结合销售数据交叉分析
概念验证级别：上传商品图 → 视觉识别 → 结合销售数据给综合洞察
"""
import os
import base64
import pandas as pd
import numpy as np
from config import OLLAMA_BASE_URL, VLM_MODEL, CLEANED_DATA_PATH
from analytics.auto_pipeline import profit_is_available


def _profit_text(df_slice, per_order=False):
    """利润可用就给数字，不可用就给一句说明，绝不返回 nan"""
    if not profit_is_available(df_slice):
        return "不可用（数据缺少成本/利润列，未做估算）"
    mean_profit = df_slice['profit_margin'].mean()
    return f"{mean_profit:.2f} 元/单" if per_order else f"{mean_profit:,.0f} 元"


# ═══════════════════════════════════════════════════
# 视觉分析
# ═══════════════════════════════════════════════════

def encode_image(image_path: str) -> str:
    """将图片编码为 base64"""
    if not os.path.exists(image_path):
        raise FileNotFoundError(f"图片不存在: {image_path}")
    with open(image_path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")


def analyze_product_image(image_path: str, model: str = None) -> str:
    """
    使用 VLM 分析商品图片

    Args:
        image_path: 商品图片路径
        model: 视觉模型名，默认使用 config 中的 VLM_MODEL

    Returns:
        视觉分析文本（商品描述、特征、预估品类等）
    """
    import ollama

    model_name = model or VLM_MODEL
    image_b64 = encode_image(image_path)

    prompt = """请仔细分析这张商品图片，用中文回答以下问题：
1. 这是什么商品？属于哪个品类（Fashion / Electronics / Home / Sports / Other）？
2. 商品的视觉特征（颜色、材质、设计风格）
3. 预估价格区间（低/中/高三档）
4. 目标客户画像（年龄段、性别倾向）

请简洁回答，每条一行。"""

    try:
        response = ollama.chat(
            model=model_name,
            messages=[{
                "role": "user",
                "content": prompt,
                "images": [image_b64],
            }]
        )
        return response["message"]["content"]
    except Exception as e:
        # 降级：如果 VLM 不可用，用文本模型 + 手动描述
        return f"[VLM 调用失败: {e}]\n请检查是否已拉取 {model_name}。运行: ollama pull {model_name}"


# ═══════════════════════════════════════════════════
# 跨模态交叉分析
# ═══════════════════════════════════════════════════

def cross_modal_analysis(image_path: str, category: str = None):
    """
    将图片分析结果与销售数据交叉分析

    Args:
        image_path: 商品图片路径
        category: 手动指定品类（可选，用于精确匹配销售数据）

    Returns:
        综合分析报告文本
    """
    print(f"📷 分析商品图片: {os.path.basename(image_path)}")

    # Step 1: 视觉分析
    visual_result = analyze_product_image(image_path)
    print(f"✅ 视觉分析完成")

    # Step 2: 加载销售数据
    if not os.path.exists(CLEANED_DATA_PATH):
        return f"{visual_result}\n\n⚠️ 销售数据未找到，无法进行交叉分析。"

    df = pd.read_csv(CLEANED_DATA_PATH)
    if 'returned' in df.columns and df['returned'].dtype == 'object':
        df['returned'] = df['returned'].map({'Yes': 1, 'No': 0})

    # Step 3: 品类识别（从视觉分析中提取 + 手动指定）
    detected_category = category
    if not detected_category:
        for cat_keyword in ['Fashion', 'Electronics', 'Home', 'Sports']:
            if cat_keyword.lower() in visual_result.lower():
                detected_category = cat_keyword
                break

    # Step 4: 交叉分析
    lines = ["## 📊 多模态商务分析报告\n"]
    lines.append("---")
    lines.append("### 🖼️ 视觉分析结果")
    lines.append(visual_result)
    lines.append("")
    lines.append("---")
    lines.append("### 📈 销售数据交叉分析")

    if detected_category and detected_category in df['category'].values:
        cat_data = df[df['category'] == detected_category]
        lines.append(f"\n品类「{detected_category}」在数据集中的表现：")
        lines.append(f"- 订单数: {len(cat_data):,}")
        lines.append(f"- 总销售额: {cat_data['total_amount'].sum():,.0f} 元")
        lines.append(f"- 平均客单价: {cat_data['total_amount'].mean():,.2f} 元")
        lines.append(f"- 退货率: {cat_data['returned'].mean():.1%}")
        lines.append(f"- 平均利润: {_profit_text(cat_data, per_order=True)}")
    else:
        lines.append(f"\n品类「{detected_category or '未识别'}」在数据集中: 未精确匹配")
        lines.append("显示全局数据作为参考:")
        lines.append(f"- 数据集总订单: {len(df):,}")
        lines.append(f"- 总销售额: {df['total_amount'].sum():,.0f} 元")
        lines.append(f"- 整体退货率: {df['returned'].mean():.1%}")

    lines.append("")
    lines.append("---")
    lines.append("### 💡 综合洞察")
    lines.append(f"基于视觉分析和销售数据的交叉对比，该商品具备以下特征：")
    if detected_category and detected_category in df['category'].values:
        _pa = profit_is_available(cat_data)
        if _pa:
            good = cat_data['profit_margin'].mean() > df['profit_margin'].mean()
            lines.append(f"- 属于{detected_category}品类，该品类在平台上表现{'良好' if good else '一般'}")
        else:
            lines.append(f"- 属于{detected_category}品类（该批次数据缺少成本列，无法给出利润维度评价）")
        lines.append(f"- 建议结合该品类退货率{cat_data['returned'].mean():.1%}优化质量管控")
    lines.append(f"- 进一步可对不同视觉特征（颜色/设计）的商品做 A/B 销售对比")

    return "\n".join(lines)


# ═══════════════════════════════════════════════════
# 多模态平台入口（供 Agent 调用）
# ═══════════════════════════════════════════════════

def multimodal_platform_demo(image_path: str = None):
    """
    多模态商务分析平台 — 概念验证入口

    如果没有真实图片，用一个模拟场景演示跨模态分析流程。
    """
    if image_path and os.path.exists(image_path):
        return cross_modal_analysis(image_path)

    # 模拟演示
    lines = [
        "## 🌐 多模态商务分析平台 — 概念验证\n",
        "### 架构说明",
        "平台支持以下多模态输入：",
        "| 模态 | 输入类型 | 分析方式 | 状态 |",
        "|------|----------|----------|------|",
        "| 📊 文本 | 结构化数据 (CSV/Excel) | Agent 自动分析 | ✅ 已实现 |",
        "| 🖼️ 图像 | 商品图片 (JPG/PNG) | Qwen-VL 视觉识别 | ✅ 已实现 |",
        "| 📈 图表 | 销售趋势图、热力图 | OCR + 数据提取 | 📋 方案阶段 |",
        "| 🎵 视频 | 商品展示视频 | 关键帧抽取 + 视觉分析 | 📋 方案阶段 |",
        "",
        "### 技术路线",
        "```",
        "商品图片 ──→ Qwen-VL ──→ 品类/特征/价格识别",
        "                              │",
        "销售数据 ──→ pandas ──→ 该品类真实销售表现",
        "                              │",
        "                 ┌────────────┘",
        "                 ↓",
        "          跨模态交叉分析报告",
        "```",
        "",
        "### 实际演示方法",
        "运行 `python multimodal_module.py --demo` 查看演示",
        "或传入真实商品图片路径进行完整分析。",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "--demo":
        print(multimodal_platform_demo())
    elif len(sys.argv) > 1 and sys.argv[1] == "--image":
        if len(sys.argv) > 2:
            print(cross_modal_analysis(sys.argv[2]))
        else:
            print("用法: python multimodal_module.py --image <图片路径>")
    else:
        print(multimodal_platform_demo())

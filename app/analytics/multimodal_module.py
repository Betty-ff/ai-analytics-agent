"""多模态商务分析模块 — 动态支持 vLLM (Qwen2.5-VL) / OpenAI / Ollama VLM 与显式数据集路径。"""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import urllib.request

import pandas as pd

from app import config
from app.analytics.auto_pipeline import profit_is_available


def _profit_text(df_slice, per_order=False):
    if not profit_is_available(df_slice):
        return "不可用（数据缺少成本/利润列，未做估算）"
    mean_profit = df_slice["profit_margin"].mean()
    return f"{mean_profit:.2f} 元/单" if per_order else f"{mean_profit:,.0f} 元"


def encode_image(image_path: str) -> str:
    if not os.path.exists(image_path):
        raise FileNotFoundError(f"图片不存在: {image_path}")
    with open(image_path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")


def analyze_product_image(
    image_path: str,
    model: str | None = None,
    *,
    provider: str | None = None,
    base_url: str | None = None,
) -> str:
    """使用动态 VLMConfig 分析商品图片（支持 vLLM/OpenAI /v1/chat/completions 与 Ollama /api/chat）。"""
    vlm_cfg = config.get_vlm_config(provider=provider, model=model, base_url=base_url)
    image_b64 = encode_image(image_path)
    mime_type = mimetypes.guess_type(image_path)[0] or "image/jpeg"

    prompt = (
        "请仔细分析这张商品图片，用中文回答以下问题：\n"
        "1. 这是什么商品？属于哪个品类（Fashion / Electronics / Home / Sports / Other）？\n"
        "2. 商品的视觉特征（颜色、材质、设计风格）\n"
        "3. 预估价格区间（低/中/高三档）\n"
        "4. 目标客户画像（年龄段、性别倾向）\n"
        "请简洁回答，每条一行。"
    )

    try:
        if vlm_cfg.provider in {"openai", "vllm"}:
            url = f"{vlm_cfg.base_url.rstrip('/')}/chat/completions"
            headers = {"Content-Type": "application/json"}
            if vlm_cfg.api_key and vlm_cfg.api_key != "EMPTY":
                headers["Authorization"] = f"Bearer {vlm_cfg.api_key}"
            body = {
                "model": vlm_cfg.model,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:{mime_type};base64,{image_b64}"},
                            },
                        ],
                    }
                ],
                "temperature": 0.1,
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(body).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=vlm_cfg.timeout_seconds) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return str(data["choices"][0]["message"]["content"]).strip()

        # Ollama HTTP API (/api/chat)，无需硬编码 import ollama
        url = f"{vlm_cfg.base_url.rstrip('/')}/api/chat"
        body = {
            "model": vlm_cfg.model,
            "stream": False,
            "messages": [{"role": "user", "content": prompt, "images": [image_b64]}],
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=vlm_cfg.timeout_seconds) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return str(data.get("message", {}).get("content", "")).strip()
    except Exception as exc:
        return f"[VLM 调用失败 ({vlm_cfg.provider}/{vlm_cfg.model}): {exc}]"


def cross_modal_analysis(
    image_path: str,
    category: str | None = None,
    *,
    cleaned_data_path: str | None = None,
    provider: str | None = None,
    model: str | None = None,
) -> str:
    """将图片视觉分析结果与指定数据集（默认当前激活清洗数据）交叉分析。"""
    visual_result = analyze_product_image(image_path, model=model, provider=provider)
    data_path = cleaned_data_path or config.CLEANED_DATA_PATH
    if not data_path or not os.path.exists(data_path):
        return f"{visual_result}\n\n⚠️ 销售数据未找到，无法进行交叉分析。"

    df = pd.read_csv(data_path)
    if "returned" in df.columns and df["returned"].dtype == "object":
        df["returned"] = df["returned"].map({"Yes": 1, "No": 0})

    detected_category = category
    if not detected_category:
        for cat_keyword in ["Fashion", "Electronics", "Home", "Sports"]:
            if cat_keyword.lower() in visual_result.lower():
                detected_category = cat_keyword
                break

    lines = [
        "## 📊 多模态商务分析报告\n",
        "---",
        "### 🖼️ 视觉分析结果",
        visual_result,
        "",
        "---",
        "### 📈 销售数据交叉分析",
    ]
    if detected_category and "category" in df.columns and detected_category in df["category"].values:
        cat_data = df[df["category"] == detected_category]
        lines.append(f"\n品类「{detected_category}」在数据集中的表现：")
        lines.append(f"- 订单数: {len(cat_data):,}")
        lines.append(f"- 总销售额: {cat_data['total_amount'].sum():,.0f} 元")
        lines.append(f"- 平均客单价: {cat_data['total_amount'].mean():,.2f} 元")
        if "returned" in cat_data.columns:
            lines.append(f"- 退货率: {cat_data['returned'].mean():.1%}")
        lines.append(f"- 平均利润: {_profit_text(cat_data, per_order=True)}")
    else:
        lines.append(f"\n品类「{detected_category or '未识别'}」在数据集中: 未精确匹配，展示全局统计：")
        lines.append(f"- 数据集总订单: {len(df):,}")
        lines.append(f"- 总销售额: {df['total_amount'].sum():,.0f} 元")
        if "returned" in df.columns:
            lines.append(f"- 整体退货率: {df['returned'].mean():.1%}")
    return "\n".join(lines)

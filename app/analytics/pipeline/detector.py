"""自动列名识别与置信度评估。"""
from __future__ import annotations

import re

import pandas as pd

from app.analytics.pipeline.patterns import (
    CLASSIFICATION_COLUMNS,
    COLUMN_PATTERNS,
    CRITICAL_COLUMNS,
    RFM_COLUMNS,
    _RETURN_FALSE,
    _RETURN_TRUE,
)

SUBSTR_MIN_LEN = 5

# 非字母数字（含中文）都当作分隔符，用于把 total_amount 切成 ['total', 'amount']
_TOKEN_SPLIT = re.compile(r"[^0-9a-z\u4e00-\u9fff]+")


def _compact(text):
    """去掉空格 / 下划线 / 连字符等分隔符并转小写，用于跨写法比较列名。

    例如 "Order Date" / "order_date" / "OrderDate" 都归一成 "orderdate"。
    """
    return _TOKEN_SPLIT.sub("", str(text).lower())


def match_score(col_lower, kw_lower, kw_index):
    """
    给「一个列名」和「一个关键词」的匹配程度打分，分数越高越可信。

    返回三元组 (score, -kw_index, len(kw_lower))，可以直接用大小比较：
      - score 越大越优先
      - score 相同时，关键词在列表里排得越靠前越优先（-index 越大）
      - 再相同，关键词越长（越具体）越优先

    分档：
      100 = 完全相等（忽略大小写与空格/下划线等分隔符）
              price vs price；Order Date vs order_date
       80 = 关键词是列名里的一个「词」 cost   vs shipping_cost
       40 = 关键词是列名的子串  （仅限长度 >= SUBSTR_MIN_LEN）
        0 = 不匹配
    """
    col_compact = _compact(col_lower)
    kw_compact = _compact(kw_lower)

    # 第 1 档：完全相等，最可信（Order Date / order_date / OrderDate 等价）
    if col_lower == kw_lower or (col_compact and col_compact == kw_compact):
        return (100, -kw_index, len(kw_compact))

    # 第 2 档：按分隔符切开后，关键词等于其中某一个词
    tokens = [_compact(t) for t in _TOKEN_SPLIT.split(col_lower) if t]
    if len(kw_compact) >= SUBSTR_MIN_LEN and kw_compact in tokens:
        return (80, -kw_index, len(kw_compact))

    # 第 3 档：子串包含（只放「关键词 ⊂ 列名」这一个方向）
    if len(kw_compact) >= SUBSTR_MIN_LEN and kw_compact in col_compact:
        return (40, -kw_index, len(kw_compact))

    return (0, -kw_index, len(kw_compact))


def detect_columns(df: pd.DataFrame) -> dict:
    """
    自动识别 DataFrame 中的列名映射

    Args:
        df: 原始 DataFrame

    Returns:
        dict: {role: original_column_name}，未识别的 role 值为 None
    """
    columns = df.columns.tolist()
    mapping = {role: None for role in COLUMN_PATTERNS}

    # ① 穷举所有 (角色, 列) 组合，每个组合取「最匹配的那个关键词」的分数。
    #    注意这里是全表扫完再挑最优，而不是扫到第一个就用。
    candidates = []
    for role, keywords in COLUMN_PATTERNS.items():
        for col in columns:
            col_lower = col.lower().strip()
            best = max(
                match_score(col_lower, kw.lower().strip(), kw_index)
                for kw_index, kw in enumerate(keywords)
            )
            if best[0] > 0:
                candidates.append((best, role, col))

    # ② 按分数从高到低依次「认领」：
    #    - 每个角色只认领一次
    #    - 每一列只能被一个角色领走（占位保护），避免 price 同时被
    #      total_amount 和 cost_price 抢走
    candidates.sort(key=lambda item: item[0], reverse=True)
    used_cols = set()
    for best, role, col in candidates:
        if mapping[role] is not None or col in used_cols:
            continue
        mapping[role] = col
        used_cols.add(col)

    return mapping


def detect_columns_report(df: pd.DataFrame, total_rows: int = None) -> str:
    """生成列名识别报告（Markdown 格式，供 UI 展示）"""
    mapping = detect_columns(df)
    columns = df.columns.tolist()
    rows = total_rows if total_rows is not None else len(df)

    lines = ["## 📋 列名识别结果\n"]
    lines.append(f"上传文件共 **{len(columns)}** 列，**{rows}** 行\n")

    # 已识别列
    identified = {k: v for k, v in mapping.items() if v is not None}
    if identified:
        lines.append("### ✅ 已识别列")
        lines.append("| 角色 | 原始列名 |")
        lines.append("|------|----------|")
        role_names = {
            "order_id": "订单 ID", "customer_id": "客户 ID",
            "category": "品类", "total_amount": "销售金额",
            "returned": "退货标识", "order_date": "订单日期",
            "region": "地区", "quantity": "数量",
            "product_id": "商品 ID", "payment_method": "支付方式",
            "customer_gender": "客户性别", "cost_price": "成本价",
            "shipping_fee": "运费", "profit_margin": "利润率",
        }
        for role, col in identified.items():
            label = role_names.get(role, role)
            lines.append(f"| {label} | `{col}` |")

    # 未识别关键列
    missing_critical = [r for r in CRITICAL_COLUMNS if mapping.get(r) is None]
    missing_rfm = [r for r in RFM_COLUMNS if mapping.get(r) is None]
    missing_cls = [r for r in CLASSIFICATION_COLUMNS if mapping.get(r) is None]

    if missing_critical:
        lines.append(f"\n### ⚠️ 未识别关键列")
        missing_labels = {
            "total_amount": "销售金额（必须）",
            "order_date": "订单日期（必须）",
        }
        for r in missing_critical:
            lines.append(f"- {missing_labels.get(r, r)}")
        lines.append(f"\n> 可用列: {', '.join(f'`{c}`' for c in columns)}")
        lines.append("> 请在下方手动指定对应列名")

    if missing_rfm and any(mapping.get(r) for r in RFM_COLUMNS):
        lines.append(f"\n### 💡 提示")
        if mapping.get("customer_id") is None:
            lines.append("- 未识别客户 ID 列，将跳过 RFM 客户分群")
        if mapping.get("returned") is None:
            lines.append("- 未识别退货列，将跳过退货预测模型")

    # 未被识别的列
    used_cols = set(v for v in mapping.values() if v is not None)
    unused = [c for c in columns if c not in used_cols]
    if unused:
        lines.append(f"\n### 🔹 未映射列（将作为特征保留）")
        lines.append(", ".join(f"`{c}`" for c in unused))

    return "\n".join(lines)


def detect_columns_with_confidence(
    df: pd.DataFrame,
    *,
    model_callable=None,
    low_conf_threshold: float = 0.6,
) -> dict:
    """两级字段映射：规则打分 →（可选）LLM 补充低置信度列与业务口径草案。"""
    mapping = detect_columns(df)
    confidence: dict[str, float] = {}
    sources: dict[str, str] = {}
    mapped_cols = {col: role for role, col in mapping.items() if col}

    for col in df.columns:
        col_lower = str(col).strip().lower()
        if col in mapped_cols:
            role = mapped_cols[col]
            best = max(
                (match_score(col_lower, kw.lower(), idx)[0] for idx, kw in enumerate(COLUMN_PATTERNS.get(role, []))),
                default=0,
            )
            confidence[col] = round(min(best / 100.0, 1.0), 2)
            sources[col] = "rule"
        else:
            confidence[col] = 0.0
            sources[col] = "unmapped"

    # 若传了 LLM 回调且存在关键缺失或低置信度列，则尝试推断（失败无损回退规则）
    missing_critical = [r for r in CRITICAL_COLUMNS if not mapping.get(r)]
    low_cols = [c for c in df.columns if confidence[c] < low_conf_threshold]
    if model_callable is not None and (missing_critical or low_cols):
        try:
            import json
            sample_preview = {
                str(c): [str(v)[:32] for v in df[c].dropna().head(5).tolist()]
                for c in low_cols[:20]
            }
            prompt = (
                "你是电商数据 Schema 映射助手。请根据列名和样例值，为以下未确定列匹配标准角色。\n"
                f"可选标准角色：{list(COLUMN_PATTERNS.keys())}\n"
                f"待识别列与样例：{json.dumps(sample_preview, ensure_ascii=False)}\n"
                "只返回 JSON 对象：{\"role\": \"column_name\"}"
            )
            raw = str(model_callable(prompt) or "").strip()
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE).strip()
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                for role, col in parsed.items():
                    if role in COLUMN_PATTERNS and col in df.columns and not mapping.get(role):
                        mapping[role] = col
                        confidence[col] = 0.7
                        sources[col] = "llm"
        except Exception:
            pass

    status_col = mapping.get("order_status")
    valid_statuses = ["completed", "paid"]
    if status_col and status_col in df.columns:
        vals = [str(v).strip().lower() for v in df[status_col].dropna().unique()[:20]]
        guessed = [v for v in vals if v in {"completed", "paid", "delivered", "success", "已完成", "已支付"}]
        if guessed:
            valid_statuses = guessed

    return {
        "mapping": mapping,
        "confidence": confidence,
        "sources": sources,
        "semantics_draft": {
            "valid_order_statuses": valid_statuses,
            "return_true_values": sorted(_RETURN_TRUE),
            "amount_formula": mapping.get("total_amount") or "",
        },
    }

"""
Agent 工具函数 — 加载已有模型，定义预测/分群/特征分析工具
支持动态切换数据源（reload_from_dir）
"""
import os
import sys
import json
import joblib
import pandas as pd
import numpy as np
from pathlib import Path
from langchain.tools import tool
import config
from sql_rag.agent_tool import create_sql_query_tool
from sql_rag.schema_introspection import build_schema_context
from sql_rag.embedding import create_embedding_provider
from sql_rag.knowledge_base import build_knowledge_base
from sql_rag.llm_reranker import create_llm_reranker
from sql_rag.ollama_model import create_ollama_model_callable
from sql_rag.rag_tool import create_knowledge_search_tool
from sql_rag.diagnosis import (
    format_diagnosis_markdown,
    run_gmv_diagnosis,
    run_returns_diagnosis,
)

# ═══════════════════════════════════════════════════
# 全局加载（模块导入时执行一次）
# ═══════════════════════════════════════════════════

_sales_model = None
_return_model = None
_feature_names = None
_rfm_data = None
_df_sample = None
_last_rfm_summary = None  # 缓存 RFM 摘要供 Agent 引用


def _ensure_sales_loaded():
    """按需加载销售预测模型与特征名（缺失的退货模型不阻塞销售类工具）。"""
    global _sales_model, _feature_names

    if _sales_model is None:
        path = config.SALES_MODEL_PATH
        if not os.path.exists(path):
            raise FileNotFoundError(f"未找到销售预测模型: {path}")
        _sales_model = joblib.load(path)

    if _feature_names is None:
        path = config.FEATURE_NAMES_PATH
        if not os.path.exists(path):
            raise FileNotFoundError(f"未找到特征名称: {path}")
        _feature_names = joblib.load(path)


def _ensure_rfm_loaded():
    """按需加载客户分群结果。"""
    global _rfm_data, _last_rfm_summary

    if _rfm_data is None:
        path = config.CUSTOMER_SEGMENTS_PATH
        if os.path.exists(path):
            _rfm_data = pd.read_csv(path)
            if _last_rfm_summary is None:
                _last_rfm_summary = _build_rfm_summary(_rfm_data)


def _ensure_sample_loaded():
    """按需加载清洗后的样本数据（用于预测演示 / 退货统计）。"""
    global _df_sample

    if _df_sample is None:
        path = config.CLEANED_DATA_PATH
        if os.path.exists(path):
            df = pd.read_csv(path, nrows=1000)
            if 'order_date' in df.columns:
                df['order_date'] = pd.to_datetime(df['order_date'], errors='coerce')
            if 'returned' in df.columns and df['returned'].dtype == 'object':
                df['returned'] = df['returned'].map({'Yes': 1, 'No': 0})
            _df_sample = df


def _ensure_loaded():
    """兼容旧调用：加载全部当前可用产物，缺失的返回模型不报错。"""
    _ensure_sales_loaded()
    _ensure_rfm_loaded()
    _ensure_sample_loaded()


def reload_from_dir(data_dir: str = None, reset: bool = False):
    """
    切换数据源并清空缓存（上传新 CSV 后调用）

    Args:
        data_dir: 动态数据目录路径，如 None 则使用 config.DYNAMIC_DATA_DIR
        reset: 设为 True 恢复到默认数据
    """
    global _sales_model, _return_model, _feature_names, _rfm_data, _df_sample, _last_rfm_summary

    if reset:
        config.reset_to_default()
    else:
        config.set_dynamic_data_dir(data_dir)

    # 清空所有缓存，下次访问时重新加载
    _sales_model = None
    _return_model = None
    _feature_names = None
    _rfm_data = None
    _df_sample = None
    _last_rfm_summary = None


def _build_rfm_summary(rfm_df):
    """构建 RFM 摘要文本"""
    lines = []
    if 'Segment' in rfm_df.columns:
        seg_stats = rfm_df.groupby('Segment').agg(
            count=('Recency', 'count'),
            avg_recency=('Recency', 'mean'),
            avg_frequency=('Frequency', 'mean'),
            avg_monetary=('Monetary', 'mean')
        )
        total = len(rfm_df)
        for seg, row in seg_stats.iterrows():
            pct = row['count'] / total * 100
            lines.append(
                f"  {seg}: {int(row['count'])} 人 ({pct:.1f}%), "
                f"平均 R={row['avg_recency']:.0f}天, F={row['avg_frequency']:.1f}次, "
                f"M={row['avg_monetary']:.0f}元"
            )
    return "\n".join(lines)


def _format_data_rows(df, n=5):
    """将 DataFrame 前 n 行格式化为文本"""
    if df is None:
        return "(数据未加载)"
    try:
        return df.head(n).to_markdown(index=False, floatfmt=".0f")
    except ImportError:
        return df.head(n).to_string(index=False)


# ═══════════════════════════════════════════════════
# Tool 1：销售预测
# ═══════════════════════════════════════════════════

@tool
def predict_sales(description: str = "") -> str:
    """
    销售金额预测。调用已训练的 LightGBM 模型，对测试集样本做预测。
    无需输入参数，自动返回最近 5 条样本的预测结果。

    返回格式：样本序号 + 预测销售额 + 实际销售额（如有）。
    """
    try:
        _ensure_sales_loaded()
        _ensure_sample_loaded()
        if _df_sample is None:
            return "[错误] 未找到清洗后的数据文件，无法取样预测"

        # 对前 5 条样本做预测
        sample = _df_sample.head(5).copy()
        # 必须严格按训练时的特征顺序对齐；缺失的特征补 0，多余的列忽略
        for f in _feature_names:
            if f not in sample.columns:
                sample[f] = 0
        X = sample[_feature_names]

        preds = _sales_model.predict(X)

        lines = ["## 销售金额预测（回归模型）\n"]
        lines.append("| 序号 | 预测销售额 | 品类 | 地区 |")
        lines.append("|------|-----------|------|------|")
        for i, p in enumerate(preds):
            cat = sample.iloc[i].get('category', 'N/A')
            region = sample.iloc[i].get('region', 'N/A')
            lines.append(f"| {i+1} | {p:,.2f} 元 | {cat} | {region} |")

        avg_pred = np.mean(preds)
        lines.append(f"\n> 5 条样本平均预测销售额: **{avg_pred:,.2f} 元**")
        lines.append("\n> ⚠️ 这只是模型对已有样本的拟合演示，不是对未来的预测。")
        return "\n".join(lines)

    except Exception as e:
        return f"[错误] 销售预测失败: {str(e)}"


# ═══════════════════════════════════════════════════
# Tool 2：客户分群
# ═══════════════════════════════════════════════════

@tool
def customer_segmentation(query: str = "") -> str:
    """
    查看客户分群结果。基于 RFM（Recency / Frequency / Monetary）的 K-Means 聚类。
    返回各客群的统计摘要：人数、占比、平均 R/F/M。

    用法：
    - 无参数：返回全部客群摘要
    - "high" / "高价值"：只看高价值客户
    """
    try:
        _ensure_rfm_loaded()
        if _rfm_data is None:
            return "[错误] 未找到客户分群数据"

        query_lower = query.lower().strip() if query else ""

        if query_lower in ("high", "高价值", "high value"):
            seg_df = _rfm_data[_rfm_data['Segment'] == '高价值客户']
            if len(seg_df) == 0:
                # 尝试英文标签
                seg_df = _rfm_data[_rfm_data['Segment'] == 'High Value']
            if len(seg_df) == 0:
                return "未找到'高价值客户'分群，可用分群: " + ", ".join(_rfm_data['Segment'].unique().tolist())

            lines = ["## 🔝 高价值客户详情\n"]
            lines.append(f"人数: {len(seg_df)}")
            lines.append(f"平均 R (距上次购买): {seg_df['Recency'].mean():.0f} 天")
            lines.append(f"平均 F (购买次数): {seg_df['Frequency'].mean():.1f} 次")
            lines.append(f"平均 M (总消费): {seg_df['Monetary'].mean():,.0f} 元")
            lines.append(f"\n前 5 名高价值客户:")
            top5 = seg_df.sort_values('Monetary', ascending=False).head(5)
            for _, row in top5.iterrows():
                lines.append(f"  客户: R={row['Recency']:.0f}天, F={row['Frequency']:.0f}次, M={row['Monetary']:,.0f}元")
            return "\n".join(lines)

        # 默认：全部客群摘要
        lines = ["## 📊 客户分群（RFM K-Means 聚类）\n"]
        lines.append(f"客户总数: {len(_rfm_data)}")
        lines.append("")
        lines.append(_last_rfm_summary or "分群数据加载失败")
        return "\n".join(lines)

    except Exception as e:
        return f"[错误] 客户分群分析失败: {str(e)}"


# ═══════════════════════════════════════════════════
# Tool 3：退货率分析
# ═══════════════════════════════════════════════════

@tool
def return_prediction(description: str = "") -> str:
    """
    退货预测分析。调用已训练的 XGBoost 分类模型。
    返回模型评估摘要：AUC、退货率分布、品类退货率排名。

    无需参数。
    """
    try:
        _ensure_sample_loaded()
        if _df_sample is None or 'returned' not in _df_sample.columns:
            return ("[提示] 当前数据集不包含退货字段（returned），"
                    "无法统计退货率或做退货预测；请先用 query_ecommerce_database "
                    "查询当前数据集中存在的字段与指标。")

        lines = ["## 📦 退货情况分析\n"]

        # 按品类计算退货率
        if _df_sample is not None and 'returned' in _df_sample.columns and 'category' in _df_sample.columns:
            cat_return = _df_sample.groupby('category')['returned'].mean().sort_values(ascending=False)
            lines.append("### 各品类退货率")
            lines.append("| 品类 | 退货率 |")
            lines.append("|------|--------|")
            for cat, rate in cat_return.items():
                lines.append(f"| {cat} | {rate:.1%} |")
            worst = cat_return.index[0] if len(cat_return) else None
            if worst is not None:
                lines.append(f"\n> 退货率最高品类：**{worst}**（{cat_return.iloc[0]:.1%}）")

        if _df_sample is not None and 'returned' in _df_sample.columns:
            overall_rate = _df_sample['returned'].mean()
            lines.append(f"\n> 整体退货率约 **{overall_rate:.1%}**")

        lines.append("> ⚠️ 本数据集退货样本占比低、且与商品/客户特征相关性弱，"
                     "预测模型判别力有限，请勿把模型输出当作可靠的退货风险结论；")
        lines.append("> 以上品类退货率为**统计事实**，可直接用于业务判断。")
        return "\n".join(lines)

    except Exception as e:
        return f"[错误] 退货预测失败: {str(e)}"


# ═══════════════════════════════════════════════════
# Tool 3.5：退货诊断（四步工作流）
# ═══════════════════════════════════════════════════

@tool
def diagnose_returns(description: str = "") -> str:
    """
    退货诊断。执行「概览→对比→归因→建议」四步工作流，返回排版好的
    markdown 报告（整体退货率、各品类退货率对比、退货原因分布和业务建议）。

    适用于用户要求「诊断退货问题 / 分析退货情况 / 为什么退货率高」等
    需要系统化退货分析的场景。无需参数。
    """
    try:
        if config.is_using_dynamic():
            return ("# 退货诊断\n\n当前数据源为用户上传数据集（宽表 sales），"
                    "四步退货诊断流程仅支持内置五表数据。请改用 "
                    "query_ecommerce_database 查询当前数据集的字段与退货相关指标；"
                    "若当前数据集缺少退货字段，请如实说明。")
        result = run_returns_diagnosis(config.get_active_db_path())
        return format_diagnosis_markdown(result, "退货诊断")
    except Exception as e:
        return f"# 退货诊断\n\n诊断失败：{str(e)}"


# ═══════════════════════════════════════════════════
# Tool 3.6：GMV 诊断（四步工作流）
# ═══════════════════════════════════════════════════

@tool
def diagnose_gmv(description: str = "") -> str:
    """
    GMV 诊断。执行「概览→对比→归因→建议」四步工作流，返回排版好的
    markdown 报告（整体 GMV/客单价、各渠道 GMV 对比、各品类 GMV 贡献和业务建议）。

    适用于用户要求「诊断 GMV / 分析销售情况 / 为什么 GMV 偏低」等
    需要系统化销售分析的场景。无需参数。
    """
    try:
        if config.is_using_dynamic():
            return ("# GMV 诊断\n\n当前数据源为用户上传数据集（宽表 sales），"
                    "四步 GMV 诊断流程仅支持内置五表数据。请改用 "
                    "query_ecommerce_database 查询当前数据集的 GMV、品类/地区分布与月度趋势，"
                    "再基于查询结果给出解读。")
        result = run_gmv_diagnosis(config.get_active_db_path())
        return format_diagnosis_markdown(result, "GMV 诊断")
    except Exception as e:
        return f"# GMV 诊断\n\n诊断失败：{str(e)}"


# ═══════════════════════════════════════════════════
# Tool 4：特征重要性
# ═══════════════════════════════════════════════════

@tool
def feature_importance(query: str = "10") -> str:
    """
    查看模型特征重要性排名。优先取树模型的 feature_importances_，
    线性模型回退到 coef_ 的绝对值。了解哪些因素对销售额影响最大。

    参数：
    - query: 显示前 N 个重要特征，如 "5" 或 "10"（默认 10）
    """
    try:
        _ensure_sales_loaded()

        top_n = int(query) if query and query.isdigit() else 10
        top_n = min(top_n, 30)

        importances = None
        # AutoML 选出的模型不一定是树模型，feature_importances_ 未必存在，
        # 线性模型要看 coef_
        if hasattr(_sales_model, "feature_importances_"):
            importances = np.asarray(_sales_model.feature_importances_, dtype=float)
        elif hasattr(_sales_model, "coef_"):
            importances = np.abs(np.asarray(_sales_model.coef_, dtype=float).ravel())
        if importances is None:
            return ("[提示] 当前最优模型不提供特征重要性（模型类型："
                    f"{type(_sales_model).__name__}）。\n"
                    "如需查看重要性，请在 AutoML 面板中对比多个模型的特征贡献，"
                    "或把 time_budget 调大让树模型胜出。")

        indices = np.argsort(importances)[::-1][:top_n]

        lines = [f"## 🔑 销售预测 — 特征重要性 Top {min(top_n, len(indices))}\n"]
        lines.append(f"模型类型：{type(_sales_model).__name__}")
        lines.append("\n| 排名 | 特征名称 | 重要度 |")
        lines.append("|------|----------|--------|")
        for rank, idx in enumerate(indices, 1):
            name = _feature_names[idx] if idx < len(_feature_names) else f"feature_{idx}"
            lines.append(f"| {rank} | {name} | {importances[idx]:.4f} |")

        return "\n".join(lines)

    except Exception as e:
        return f"[错误] 特征重要性分析失败: {str(e)}"


# ═══════════════════════════════════════════════════
# 工具注册表
# ═══════════════════════════════════════════════════

_static_schema_context = Path(config.SQL_SCHEMA_CONTEXT_PATH).read_text(encoding="utf-8")
_sql_metrics = json.loads(
    Path(config.SQL_METRICS_PATH).read_text(encoding="utf-8")
)
_sql_measures = json.loads(
    Path(config.SQL_MEASURES_PATH).read_text(encoding="utf-8")
)
_sql_dimensions = json.loads(
    Path(config.SQL_DIMENSIONS_PATH).read_text(encoding="utf-8")
)
def _lazy_sql_model_callable(prompt: str) -> str:
    """延迟解析活跃 LLM 配置，避免导入期急切实例化远程客户端。"""
    callable_fn = create_ollama_model_callable(
        temperature=0.0,
        num_predict=512,
    )
    return callable_fn(prompt)


def _lazy_reranker_callable(query_text: str, candidates: list):
    """延迟初始化 LLM 重排器。"""
    reranker = create_llm_reranker()
    if reranker is None:
        return candidates
    return reranker(query_text, candidates)


_sql_model_callable = _lazy_sql_model_callable

# 受控指标动态加载：切换数据源后 get_active_metrics_path 指向宽表版指标，
# 这里按路径缓存、按需重读，实现「换数据不换口径」。
_active_metrics_cache_path: str | None = None
_active_metrics_cache: list | None = None


def _get_active_metrics():
    """返回当前激活的受控指标列表（带路径缓存，切换数据源后自动重读）。"""
    global _active_metrics_cache_path, _active_metrics_cache
    path = config.get_active_metrics_path()
    if path != _active_metrics_cache_path or _active_metrics_cache is None:
        _active_metrics_cache = json.loads(
            Path(path).read_text(encoding="utf-8")
        )
        _active_metrics_cache_path = path
    return _active_metrics_cache


def _get_sql_schema_context() -> str:
    """内置 5 表用静态 Schema；上传宽表按当前 SQLite 实时生成。"""
    if config.is_using_dynamic():
        try:
            return build_schema_context(config.get_active_db_path(), "sales")
        except Exception:
            # 绝不能退回内置五表 Schema，否则模型会按内置表结构生成错误 SQL。
            return "（当前上传数据集的表结构读取失败，请先用 SELECT name FROM sqlite_master 确认表结构）"
    return _static_schema_context


def _get_sql_measures():
    return None if config.is_using_dynamic() else _sql_measures


def _get_sql_dimensions():
    return None if config.is_using_dynamic() else _sql_dimensions


query_ecommerce_database = create_sql_query_tool(
    config.get_active_db_path,
    _get_sql_schema_context,
    _sql_model_callable,
    metrics=_get_active_metrics,
    measures=_get_sql_measures,
    dimensions=_get_sql_dimensions,
)

_knowledge_base = build_knowledge_base(
    {
        "metric_dictionary": Path(
            config.SQL_METRIC_DICTIONARY_PATH
        ).read_text(encoding="utf-8"),
        "analysis_report": Path(
            config.SQL_ANALYSIS_REPORT_PATH
        ).read_text(encoding="utf-8"),
        "schema_card": Path(
            config.SQL_SCHEMA_CARD_PATH
        ).read_text(encoding="utf-8"),
        "data_limitations": Path(
            config.SQL_DATA_LIMITATIONS_PATH
        ).read_text(encoding="utf-8"),
        "baseline_metrics": Path(
            config.SQL_BASELINE_METRICS_PATH
        ).read_text(encoding="utf-8"),
    },
    embedding_provider=create_embedding_provider(),
    retrieval_strategy=config.RETRIEVAL_STRATEGY,
    legacy_section_rules_enabled=(
        config.LEGACY_SECTION_RULES_ENABLED
    ),
    reranker=create_llm_reranker(),
)
search_metric_knowledge = create_knowledge_search_tool(
    _knowledge_base,
    top_k=5,
)

ALL_TOOLS = [
    predict_sales,
    customer_segmentation,
    return_prediction,
    diagnose_returns,
    diagnose_gmv,
    feature_importance,
    query_ecommerce_database,
    search_metric_knowledge,
]

# 上传数据集（宽表 sales）模式下的工具集：
# 只保留针对当前数据集的查询/ML 工具；五表诊断工具（diagnose_*）与内置知识库
# （search_metric_knowledge）的数据范围是内置示例数据，动态模式下不能暴露给模型。
DYNAMIC_TOOLS = [
    predict_sales,
    customer_segmentation,
    return_prediction,
    feature_importance,
    query_ecommerce_database,
]

TOOL_DESCRIPTIONS = {
    "predict_sales": "预测订单销售额，基于用户/商品特征",
    "customer_segmentation": "RFM 客户分群：高价值、潜力、一般、流失风险",
    "return_prediction": "退货预测分析，查看各品类退货率",
    "diagnose_returns": "退货诊断四步工作流：概览→对比→归因→建议",
    "diagnose_gmv": "GMV 诊断四步工作流：概览→对比→归因→建议",
    "feature_importance": "查看哪些特征对销售额影响最大",
    "query_ecommerce_database": (
        "查询任务一电商数据库；优先使用受控指标，未命中时回退只读 Text-to-SQL"
    ),
    "search_metric_knowledge": (
        "检索指标口径、Schema 说明、分析报告和数据限制，并返回来源"
    ),
}


_SCOPED_TOOLS_LOCK = None
_SCOPED_TOOLS_CACHE = None
_SCOPED_TOOLS_MAX_CACHE = 32


def build_tools_for_dataset(
    *,
    db_path: str | Path,
    artifacts_dir: str | Path,
    is_dynamic: bool,
    metrics_path: str | Path | None = None,
    schema_pack: str = "builtin",
    version_key: str = "",
) -> list:
    """为指定租户/数据集构建独立闭包的工具集（线程安全 LRU 缓存）。

    绝不读写全局 ``config._using_dynamic`` 或模块级 ``_sales_model``。
    """
    import threading
    from collections import OrderedDict

    global _SCOPED_TOOLS_LOCK, _SCOPED_TOOLS_CACHE
    if _SCOPED_TOOLS_LOCK is None:
        _SCOPED_TOOLS_LOCK = threading.Lock()
    if _SCOPED_TOOLS_CACHE is None:
        _SCOPED_TOOLS_CACHE = OrderedDict()

    resolved_db = str(Path(db_path).resolve())
    resolved_art = str(Path(artifacts_dir).resolve())
    resolved_metrics = str(
        Path(
            metrics_path
            or (config.WIDE_METRICS_PATH if is_dynamic else config.SQL_METRICS_PATH)
        ).resolve()
    )
    if not version_key:
        try:
            version_key = str(Path(resolved_db).stat().st_mtime_ns)
        except OSError:
            version_key = "0"

    cache_key = (resolved_db, resolved_art, bool(is_dynamic), resolved_metrics, schema_pack, version_key)
    with _SCOPED_TOOLS_LOCK:
        cached = _SCOPED_TOOLS_CACHE.get(cache_key)
        if cached is not None:
            _SCOPED_TOOLS_CACHE.move_to_end(cache_key)
            return list(cached)

    scoped_metrics = json.loads(Path(resolved_metrics).read_text(encoding="utf-8"))

    def _get_scoped_db_path() -> str:
        return resolved_db

    def _get_scoped_metrics():
        return scoped_metrics

    def _get_scoped_schema() -> str:
        if is_dynamic:
            try:
                return build_schema_context(resolved_db, "sales")
            except Exception:
                return "（当前上传数据集的表结构读取失败，请先用 SELECT name FROM sqlite_master 确认表结构）"
        return _static_schema_context

    def _get_scoped_measures():
        return None if is_dynamic else _sql_measures

    def _get_scoped_dimensions():
        return None if is_dynamic else _sql_dimensions

    scoped_sql_tool = create_sql_query_tool(
        _get_scoped_db_path,
        _get_scoped_schema,
        _sql_model_callable,
        metrics=_get_scoped_metrics,
        measures=_get_scoped_measures,
        dimensions=_get_scoped_dimensions,
    )

    tools_list = [
        predict_sales,
        customer_segmentation,
        return_prediction,
        feature_importance,
        scoped_sql_tool,
    ]
    if not is_dynamic:
        tools_list.extend([diagnose_returns, diagnose_gmv, search_metric_knowledge])

    with _SCOPED_TOOLS_LOCK:
        _SCOPED_TOOLS_CACHE[cache_key] = list(tools_list)
        _SCOPED_TOOLS_CACHE.move_to_end(cache_key)
        while len(_SCOPED_TOOLS_CACHE) > _SCOPED_TOOLS_MAX_CACHE:
            _SCOPED_TOOLS_CACHE.popitem(last=False)

    return list(tools_list)

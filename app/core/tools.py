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
import threading
from collections import OrderedDict
from pathlib import Path
from langchain.tools import tool
from app import config
from app.sql_rag.agent_tool import create_sql_query_tool
from app.sql_rag.schema_introspection import build_schema_context
from app.sql_rag.semantic_layer import build_wide_semantic_catalog
from app.sql_rag.embedding import create_embedding_provider
from app.sql_rag.knowledge_base import build_knowledge_base
from app.sql_rag.llm_reranker import create_llm_reranker
from app.sql_rag.ollama_model import create_ollama_model_callable
from app.sql_rag.rag_tool import create_knowledge_search_tool
from app.sql_rag.diagnosis import (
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


_wide_semantic_cache_key: tuple[str, int] | None = None
_wide_semantic_cache: tuple[list, list] | None = None


def _get_active_wide_semantic_catalog() -> tuple[list, list]:
    """按路径与 mtime 缓存动态宽表 L2 度量/维度白名单。"""
    global _wide_semantic_cache_key, _wide_semantic_cache
    db_path = config.get_active_db_path()
    try:
        mtime_ns = Path(db_path).stat().st_mtime_ns
    except OSError:
        return [], []
    key = (str(Path(db_path).resolve()), mtime_ns)
    if key != _wide_semantic_cache_key or _wide_semantic_cache is None:
        _wide_semantic_cache = build_wide_semantic_catalog(db_path, "sales")
        _wide_semantic_cache_key = key
    return _wide_semantic_cache


def _get_sql_measures():
    if config.is_using_dynamic():
        measures, _dims = _get_active_wide_semantic_catalog()
        return measures or None
    return _sql_measures


def _get_sql_dimensions():
    if config.is_using_dynamic():
        _measures, dims = _get_active_wide_semantic_catalog()
        return dims or None
    return _sql_dimensions


query_ecommerce_database = create_sql_query_tool(
    config.get_active_db_path,
    _get_sql_schema_context,
    _sql_model_callable,
    metrics=_get_active_metrics,
    measures=_get_sql_measures,
    dimensions=_get_sql_dimensions,
)

_KB_LOCK = threading.Lock()
_KB_CACHE: dict[str, object] = {}


def _get_knowledge_base(schema_pack: str = "builtin"):
    """按 schema_pack 懒加载并缓存知识库，避免导入期急切创建 Embedding/Reranker。"""
    pack = (schema_pack or "builtin").strip().lower()
    with _KB_LOCK:
        kb = _KB_CACHE.get(pack)
        if kb is not None:
            return kb

    docs: dict[str, str] = {}
    if pack == "olist":
        olist_dir = Path(config.BASE_DIR) / "knowledge" / "olist"
        for key, fname in (
            ("schema_card", "schema_card.md"),
            ("data_limitations", "data_limitations.md"),
            ("metric_dictionary", "metrics.json"),
        ):
            fp = olist_dir / fname
            if fp.exists():
                docs[key] = fp.read_text(encoding="utf-8")
    if not docs:
        docs = {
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
        }

    kb = build_knowledge_base(
        docs,
        embedding_provider=create_embedding_provider(),
        retrieval_strategy=config.RETRIEVAL_STRATEGY,
        legacy_section_rules_enabled=(
            config.LEGACY_SECTION_RULES_ENABLED
        ),
        reranker=_lazy_reranker_callable,
    )
    with _KB_LOCK:
        _KB_CACHE[pack] = kb
    return kb


class _LazyKnowledgeBaseProxy:
    """延迟代理：在首次 search 时才构建对应 schema_pack 的知识库。"""

    def __init__(self, schema_pack: str = "builtin") -> None:
        self._schema_pack = schema_pack

    def search(self, query: str, top_k: int = 5):
        return _get_knowledge_base(self._schema_pack).search(query, top_k=top_k)


_knowledge_base = _LazyKnowledgeBaseProxy("builtin")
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


_SCOPED_TOOLS_LOCK = threading.Lock()
_SCOPED_TOOLS_CACHE: OrderedDict = OrderedDict()
_SCOPED_TOOLS_MAX_CACHE = 32


def build_tools_for_dataset(
    *,
    db_path: str | Path,
    artifacts_dir: str | Path,
    is_dynamic: bool,
    metrics_path: str | Path | None = None,
    schema_pack: str = "builtin",
    version_key: str = "",
    workspace_id: str = "",
    dataset_id: str | None = None,
    verified_query_resolver=None,
) -> list:
    """为指定租户/数据集构建独立闭包的工具集（线程安全 LRU 缓存）。

    绝不读写全局 ``config._using_dynamic`` 或模块级 ``_sales_model``。
    当传入 ``verified_query_resolver`` 时，缓存键显式包含 ``workspace_id`` /
    ``dataset_id``，防止共用只读种子库的不同租户误共享闭包。
    """

    resolved_db = str(Path(db_path).resolve())
    resolved_art = str(Path(artifacts_dir).resolve())
    default_metrics_path = (
        config.WIDE_METRICS_PATH
        if is_dynamic
        else config.resolve_knowledge_file("metrics.json", schema_pack)
    )
    resolved_metrics = str(Path(metrics_path or default_metrics_path).resolve())
    if not version_key:
        try:
            version_key = str(Path(resolved_db).stat().st_mtime_ns)
        except OSError:
            version_key = "0"

    use_wide_l2 = bool(is_dynamic) or (schema_pack or "").strip().lower() == "custom"
    # 注意：verified_query_resolver 是按请求/租户闭包构建的可调用对象，
    # 若存在 resolver 则跳过跨请求 LRU 共享，避免命中已变更的 DB 模板快照。
    cache_key = (
        resolved_db,
        resolved_art,
        bool(is_dynamic),
        resolved_metrics,
        schema_pack,
        version_key,
        workspace_id or "",
        dataset_id or "",
        verified_query_resolver is not None,
    )
    if verified_query_resolver is None:
        with _SCOPED_TOOLS_LOCK:
            cached = _SCOPED_TOOLS_CACHE.get(cache_key)
            if cached is not None:
                _SCOPED_TOOLS_CACHE.move_to_end(cache_key)
                return list(cached)

    scoped_metrics = json.loads(Path(resolved_metrics).read_text(encoding="utf-8"))
    pack_schema_path = Path(config.resolve_knowledge_file("schema_context.json", schema_pack))
    pack_schema_text = (
        pack_schema_path.read_text(encoding="utf-8")
        if pack_schema_path.exists()
        else _static_schema_context
    )
    if use_wide_l2:
        pack_measures, pack_dimensions = build_wide_semantic_catalog(resolved_db, "sales")
    else:
        pack_measures_path = Path(config.resolve_knowledge_file("measures.json", schema_pack))
        pack_dimensions_path = Path(config.resolve_knowledge_file("dimensions.json", schema_pack))
        pack_measures = json.loads(pack_measures_path.read_text(encoding="utf-8")) if pack_measures_path.exists() else _sql_measures
        pack_dimensions = json.loads(pack_dimensions_path.read_text(encoding="utf-8")) if pack_dimensions_path.exists() else _sql_dimensions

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
        return pack_schema_text

    def _get_scoped_measures():
        return pack_measures or None

    def _get_scoped_dimensions():
        return pack_dimensions or None

    scoped_sql_tool = create_sql_query_tool(
        _get_scoped_db_path,
        _get_scoped_schema,
        _sql_model_callable,
        metrics=_get_scoped_metrics,
        measures=_get_scoped_measures,
        dimensions=_get_scoped_dimensions,
        schema_pack=schema_pack,
        verified_query_resolver=verified_query_resolver,
    )

    # ── 租户/数据集隔离的 4 个 ML 工具闭包（零模块全局读写） ──
    from langchain_core.tools import StructuredTool

    _art_path = Path(resolved_art)
    _state: dict = {
        "sales_model": None,
        "feature_names": None,
        "rfm_data": None,
        "rfm_summary": None,
        "df_sample": None,
    }

    def _load_scoped_sales():
        if _state["sales_model"] is None:
            m_path = _art_path / "sales_predictor.pkl"
            if not m_path.exists():
                raise FileNotFoundError(f"未找到销售预测模型: {m_path}")
            _state["sales_model"] = joblib.load(m_path)
        if _state["feature_names"] is None:
            f_path = _art_path / "feature_names.pkl"
            if not f_path.exists():
                raise FileNotFoundError(f"未找到特征名称: {f_path}")
            _state["feature_names"] = joblib.load(f_path)

    def _load_scoped_rfm():
        if _state["rfm_data"] is None:
            r_path = _art_path / "customer_segments.csv"
            if r_path.exists():
                _state["rfm_data"] = pd.read_csv(r_path)
                _state["rfm_summary"] = _build_rfm_summary(_state["rfm_data"])

    def _load_scoped_sample():
        if _state["df_sample"] is None:
            c_path = _art_path / "预处理结果.csv"
            if c_path.exists():
                df = pd.read_csv(c_path, nrows=1000)
                if "order_date" in df.columns:
                    df["order_date"] = pd.to_datetime(df["order_date"], errors="coerce")
                if "returned" in df.columns and df["returned"].dtype == "object":
                    df["returned"] = df["returned"].map({"Yes": 1, "No": 0})
                _state["df_sample"] = df

    def _scoped_predict_sales(description: str = "") -> str:
        try:
            _load_scoped_sales()
            _load_scoped_sample()
            df_s = _state["df_sample"]
            if df_s is None:
                return "[错误] 未找到清洗后的数据文件，无法取样预测"
            sample = df_s.head(5).copy()
            feat_names = _state["feature_names"]
            for f in feat_names:
                if f not in sample.columns:
                    sample[f] = 0
            preds = _state["sales_model"].predict(sample[feat_names])
            lines = ["## 销售金额预测（回归模型）\n", "| 序号 | 预测销售额 | 品类 | 地区 |", "|------|-----------|------|------|"]
            for i, p in enumerate(preds):
                lines.append(f"| {i+1} | {p:,.2f} 元 | {sample.iloc[i].get('category', 'N/A')} | {sample.iloc[i].get('region', 'N/A')} |")
            lines.append(f"\n> 5 条样本平均预测销售额: **{float(np.mean(preds)):,.2f} 元**")
            lines.append("\n> ⚠️ 这只是模型对已有样本的拟合演示，不是对未来的预测。")
            return "\n".join(lines)
        except Exception as e:
            return f"[错误] 销售预测失败: {e}"

    def _scoped_customer_segmentation(query: str = "") -> str:
        try:
            _load_scoped_rfm()
            rfm_df = _state["rfm_data"]
            if rfm_df is None:
                return "[错误] 未找到客户分群数据"
            q = (query or "").lower().strip()
            if q in ("high", "高价值", "high value"):
                seg_df = rfm_df[rfm_df["Segment"] == "高价值客户"]
                if len(seg_df) == 0:
                    seg_df = rfm_df[rfm_df["Segment"] == "High Value"]
                if len(seg_df) == 0:
                    return "未找到'高价值客户'分群，可用分群: " + ", ".join(rfm_df["Segment"].unique().tolist())
                lines = [
                    "## 🔝 高价值客户详情\n",
                    f"人数: {len(seg_df)}",
                    f"平均 R (距上次购买): {seg_df['Recency'].mean():.0f} 天",
                    f"平均 F (购买次数): {seg_df['Frequency'].mean():.1f} 次",
                    f"平均 M (总消费): {seg_df['Monetary'].mean():,.0f} 元",
                ]
                return "\n".join(lines)
            return "\n".join(["## 📊 客户分群（RFM K-Means 聚类）\n", f"客户总数: {len(rfm_df)}", "", _state["rfm_summary"] or "分群数据加载失败"])
        except Exception as e:
            return f"[错误] 客户分群分析失败: {e}"

    def _scoped_return_prediction(description: str = "") -> str:
        try:
            _load_scoped_sample()
            df_s = _state["df_sample"]
            if df_s is None or "returned" not in df_s.columns:
                return "[提示] 当前数据集不包含退货字段（returned），无法统计退货率或做退货预测。"
            lines = ["## 📦 退货情况分析\n"]
            if "category" in df_s.columns:
                cat_return = df_s.groupby("category")["returned"].mean().sort_values(ascending=False)
                lines.extend(["### 各品类退货率", "| 品类 | 退货率 |", "|------|--------|"])
                for cat, rate in cat_return.items():
                    lines.append(f"| {cat} | {rate:.1%} |")
            lines.append(f"\n> 整体退货率约 **{df_s['returned'].mean():.1%}**")
            return "\n".join(lines)
        except Exception as e:
            return f"[错误] 退货预测失败: {e}"

    def _scoped_feature_importance(query: str = "10") -> str:
        try:
            _load_scoped_sales()
            model = _state["sales_model"]
            feat_names = _state["feature_names"]
            top_n = min(int(query) if query and str(query).isdigit() else 10, 30)
            importances = None
            if hasattr(model, "feature_importances_"):
                importances = np.asarray(model.feature_importances_, dtype=float)
            elif hasattr(model, "coef_"):
                importances = np.abs(np.asarray(model.coef_, dtype=float).ravel())
            if importances is None:
                return f"[提示] 当前最优模型不提供特征重要性（模型类型：{type(model).__name__}）。"
            indices = np.argsort(importances)[::-1][:top_n]
            lines = [f"## 🔑 销售预测 — 特征重要性 Top {min(top_n, len(indices))}\n", f"模型类型：{type(model).__name__}", "\n| 排名 | 特征名称 | 重要度 |", "|------|----------|--------|"]
            for rank, idx in enumerate(indices, 1):
                name = feat_names[idx] if idx < len(feat_names) else f"feature_{idx}"
                lines.append(f"| {rank} | {name} | {importances[idx]:.4f} |")
            return "\n".join(lines)
        except Exception as e:
            return f"[错误] 特征重要性分析失败: {e}"

    def _scoped_diagnose_returns(description: str = "") -> str:
        try:
            if is_dynamic:
                return (
                    "# 退货诊断\n\n当前数据源为用户上传数据集（宽表 sales），"
                    "四步退货诊断流程仅支持内置五表数据。请改用 "
                    "query_ecommerce_database 查询当前数据集的字段与退货相关指标。"
                )
            result = run_returns_diagnosis(resolved_db)
            return format_diagnosis_markdown(result, "退货诊断")
        except Exception as e:
            return f"# 退货诊断\n\n诊断失败：{str(e)}"

    def _scoped_diagnose_gmv(description: str = "") -> str:
        try:
            if is_dynamic:
                return (
                    "# GMV 诊断\n\n当前数据源为用户上传数据集（宽表 sales），"
                    "四步 GMV 诊断流程仅支持内置五表数据。请改用 "
                    "query_ecommerce_database 查询当前数据集的 GMV、品类/地区分布与月度趋势。"
                )
            result = run_gmv_diagnosis(resolved_db)
            return format_diagnosis_markdown(result, "GMV 诊断")
        except Exception as e:
            return f"# GMV 诊断\n\n诊断失败：{str(e)}"

    tools_list = [
        StructuredTool.from_function(_scoped_predict_sales, name="predict_sales", description=predict_sales.description),
        StructuredTool.from_function(_scoped_customer_segmentation, name="customer_segmentation", description=customer_segmentation.description),
        StructuredTool.from_function(_scoped_return_prediction, name="return_prediction", description=return_prediction.description),
        StructuredTool.from_function(_scoped_feature_importance, name="feature_importance", description=feature_importance.description),
        scoped_sql_tool,
    ]
    if not is_dynamic:
        scoped_knowledge_tool = create_knowledge_search_tool(
            _LazyKnowledgeBaseProxy(schema_pack),
            top_k=5,
        )
        tools_list.extend([
            StructuredTool.from_function(_scoped_diagnose_returns, name="diagnose_returns", description=diagnose_returns.description),
            StructuredTool.from_function(_scoped_diagnose_gmv, name="diagnose_gmv", description=diagnose_gmv.description),
            scoped_knowledge_tool,
        ])

    if verified_query_resolver is None:
        with _SCOPED_TOOLS_LOCK:
            _SCOPED_TOOLS_CACHE[cache_key] = list(tools_list)
            _SCOPED_TOOLS_CACHE.move_to_end(cache_key)
            while len(_SCOPED_TOOLS_CACHE) > _SCOPED_TOOLS_MAX_CACHE:
                _SCOPED_TOOLS_CACHE.popitem(last=False)

    return list(tools_list)

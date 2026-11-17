"""
AI 智能模块 — 全局配置
支持动态切换数据源（上传新 CSV 后热更新所有路径）
"""
import os

# ── 路径 ──────────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(BASE_DIR)

# 任务一数据库与 Text-to-SQL 知识文件
ECOMMERCE_DB_PATH = os.environ.get(
    "ECOMMERCE_DB_PATH",
    os.path.join(BASE_DIR, "data", "ecommerce.db"),
)
SQL_SCHEMA_CONTEXT_PATH = os.path.join(
    BASE_DIR,
    "knowledge",
    "schema_context.json",
)
SQL_METRICS_PATH = os.path.join(
    BASE_DIR,
    "knowledge",
    "metrics.json",
)
SQL_METRIC_ALIASES_PATH = os.path.join(
    BASE_DIR,
    "knowledge",
    "metric_aliases.json",
)
SQL_SCHEMA_CARD_PATH = os.path.join(
    BASE_DIR,
    "knowledge",
    "schema_card.md",
)
SQL_METRIC_DICTIONARY_PATH = os.path.join(
    BASE_DIR,
    "knowledge",
    "task01_metric_dictionary.md",
)
SQL_ANALYSIS_REPORT_PATH = os.path.join(
    BASE_DIR,
    "knowledge",
    "task01_analysis_report.md",
)
SQL_DATA_LIMITATIONS_PATH = os.path.join(
    BASE_DIR,
    "knowledge",
    "data_limitations.md",
)

# 默认基线数据随工作副本保存，避免依赖原始项目的上级目录结构
BASELINE_DATA_DIR = os.path.join(BASE_DIR, "baseline_data")
_DEFAULT_DATA_DIR = BASELINE_DATA_DIR
_DEFAULT_CLEANED_DIR = BASELINE_DATA_DIR

# 上传新 CSV 后使用的动态数据目录
DYNAMIC_DATA_DIR = os.path.join(BASE_DIR, "dynamic_data")

# 当前活跃路径（可被 set_dynamic_data_dir 切换）
SALES_MODEL_PATH = os.path.join(_DEFAULT_DATA_DIR, "sales_predictor.pkl")
RETURN_MODEL_PATH = os.path.join(_DEFAULT_DATA_DIR, "return_predictor.pkl")
FEATURE_NAMES_PATH = os.path.join(_DEFAULT_DATA_DIR, "feature_names.pkl")
CUSTOMER_SEGMENTS_PATH = os.path.join(_DEFAULT_DATA_DIR, "customer_segments.csv")
CLEANED_DATA_PATH = os.path.join(_DEFAULT_CLEANED_DIR, "预处理结果.csv")

# ── 动态数据目录 ──────────────────────────────────
_using_dynamic = False


def set_dynamic_data_dir(data_dir: str = None):
    """
    将所有路径切换到动态数据目录（上传新 CSV 后调用）

    Args:
        data_dir: 动态数据目录，默认为 ./dynamic_data/
    """
    global SALES_MODEL_PATH, RETURN_MODEL_PATH, FEATURE_NAMES_PATH
    global CUSTOMER_SEGMENTS_PATH, CLEANED_DATA_PATH
    global DYNAMIC_DATA_DIR, _using_dynamic

    if data_dir:
        DYNAMIC_DATA_DIR = data_dir

    SALES_MODEL_PATH = os.path.join(DYNAMIC_DATA_DIR, "sales_predictor.pkl")
    RETURN_MODEL_PATH = os.path.join(DYNAMIC_DATA_DIR, "return_predictor.pkl")
    FEATURE_NAMES_PATH = os.path.join(DYNAMIC_DATA_DIR, "feature_names.pkl")
    CUSTOMER_SEGMENTS_PATH = os.path.join(DYNAMIC_DATA_DIR, "customer_segments.csv")
    CLEANED_DATA_PATH = os.path.join(DYNAMIC_DATA_DIR, "预处理结果.csv")
    _using_dynamic = True


def reset_to_default():
    """恢复到默认数据路径"""
    global SALES_MODEL_PATH, RETURN_MODEL_PATH, FEATURE_NAMES_PATH
    global CUSTOMER_SEGMENTS_PATH, CLEANED_DATA_PATH
    global _using_dynamic

    SALES_MODEL_PATH = os.path.join(_DEFAULT_DATA_DIR, "sales_predictor.pkl")
    RETURN_MODEL_PATH = os.path.join(_DEFAULT_DATA_DIR, "return_predictor.pkl")
    FEATURE_NAMES_PATH = os.path.join(_DEFAULT_DATA_DIR, "feature_names.pkl")
    CUSTOMER_SEGMENTS_PATH = os.path.join(_DEFAULT_DATA_DIR, "customer_segments.csv")
    CLEANED_DATA_PATH = os.path.join(_DEFAULT_CLEANED_DIR, "预处理结果.csv")
    _using_dynamic = False


def is_using_dynamic() -> bool:
    """是否正在使用动态数据"""
    return _using_dynamic


# ── Ollama ────────────────────────────────────────
OLLAMA_BASE_URL = "http://localhost:11434"
LLM_MODEL = "qwen2.5:7b"          # 主 Agent 模型（4.7GB，RTX 4060 8GB 最佳选择）
VLM_MODEL = "llava:7b"             # 多模态视觉模型（qwen2.5-vl 在 Ollama 上不可用，改用 llava）

# ── Agent ─────────────────────────────────────────
AGENT_TEMPERATURE = 0.1           # 低温度保证稳定输出
AGENT_MAX_ITERATIONS = 5          # 最多推理轮数
INTENT_ROUTER_MODE = os.environ.get(
    "INTENT_ROUTER_MODE",
    "manual",
).strip().lower()
if INTENT_ROUTER_MODE not in {"manual", "hybrid"}:
    INTENT_ROUTER_MODE = "manual"

# ── RAG 路由与检索 ────────────────────────────────
KNOWLEDGE_ROUTER_MODE = os.environ.get(
    "KNOWLEDGE_ROUTER_MODE",
    "llm",
).strip().lower()
if KNOWLEDGE_ROUTER_MODE not in {"llm", "manual", "hybrid"}:
    KNOWLEDGE_ROUTER_MODE = "llm"

KNOWLEDGE_PLAN_MIN_CONFIDENCE = float(
    os.environ.get("KNOWLEDGE_PLAN_MIN_CONFIDENCE", "0.65")
)

RETRIEVAL_STRATEGY = os.environ.get(
    "RETRIEVAL_STRATEGY",
    "hybrid",
).strip().lower()
if RETRIEVAL_STRATEGY not in {"tfidf", "hybrid"}:
    RETRIEVAL_STRATEGY = "hybrid"

EMBEDDING_PROVIDER = os.environ.get(
    "EMBEDDING_PROVIDER",
    "ollama",
).strip().lower()
EMBEDDING_MODEL = os.environ.get(
    "EMBEDDING_MODEL",
    "bge-m3",
).strip()
HYBRID_RERANKER_MODE = os.environ.get(
    "HYBRID_RERANKER_MODE",
    "llm",
).strip().lower()
if HYBRID_RERANKER_MODE not in {"llm", "none"}:
    HYBRID_RERANKER_MODE = "llm"
LEGACY_SECTION_RULES_ENABLED = os.environ.get(
    "LEGACY_SECTION_RULES_ENABLED",
    "false",
).strip().lower() in {"1", "true", "yes", "on"}

# ── AutoML ────────────────────────────────────────
AUTOML_TIME_BUDGET = 60           # 自动训练时间预算（秒）
AUTOML_TASK = "classification"    # 分类 or regression

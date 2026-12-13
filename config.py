"""
AI 智能模块 — 全局配置
支持动态切换数据源（上传新 CSV 后热更新所有路径）
"""
import os
from pathlib import Path

# 加载项目根目录 .env（若存在，用于注入 API Key 等敏感配置）
try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent / ".env")
except ImportError:
    pass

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
SQL_MEASURES_PATH = os.path.join(
    BASE_DIR,
    "knowledge",
    "measures.json",
)
SQL_DIMENSIONS_PATH = os.path.join(
    BASE_DIR,
    "knowledge",
    "dimensions.json",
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
SQL_BASELINE_METRICS_PATH = os.path.join(
    BASE_DIR,
    "knowledge",
    "baseline_metrics.md",
)

# 默认基线数据随工作副本保存，避免依赖原始项目的上级目录结构。
# 初始态统一为 ecommerce.db（3,000 订单）生成的 default_artifacts；
# 该目录尚未生成时回退到旧的 baseline_data，保证老工作副本仍可启动。
BASELINE_DATA_DIR = os.path.join(BASE_DIR, "baseline_data")
DEFAULT_ARTIFACTS_DIR = os.environ.get(
    "DEFAULT_ARTIFACTS_DIR",
    os.path.join(BASE_DIR, "default_artifacts"),
)
DEFAULT_DATASET_LABEL = "内置电商数据（3,000 订单）"


def _resolve_default_data_dir() -> str:
    """优先使用统一初始态产物；未生成时回退 baseline_data。"""
    cleaned = os.path.join(DEFAULT_ARTIFACTS_DIR, "预处理结果.csv")
    return DEFAULT_ARTIFACTS_DIR if os.path.exists(cleaned) else BASELINE_DATA_DIR


_DEFAULT_DATA_DIR = _resolve_default_data_dir()
_DEFAULT_CLEANED_DIR = _DEFAULT_DATA_DIR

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
    """恢复到默认数据路径（统一初始态 default_artifacts）。"""
    global SALES_MODEL_PATH, RETURN_MODEL_PATH, FEATURE_NAMES_PATH
    global CUSTOMER_SEGMENTS_PATH, CLEANED_DATA_PATH
    global _DEFAULT_DATA_DIR, _DEFAULT_CLEANED_DIR, _using_dynamic

    _DEFAULT_DATA_DIR = _resolve_default_data_dir()
    _DEFAULT_CLEANED_DIR = _DEFAULT_DATA_DIR
    SALES_MODEL_PATH = os.path.join(_DEFAULT_DATA_DIR, "sales_predictor.pkl")
    RETURN_MODEL_PATH = os.path.join(_DEFAULT_DATA_DIR, "return_predictor.pkl")
    FEATURE_NAMES_PATH = os.path.join(_DEFAULT_DATA_DIR, "feature_names.pkl")
    CUSTOMER_SEGMENTS_PATH = os.path.join(_DEFAULT_DATA_DIR, "customer_segments.csv")
    CLEANED_DATA_PATH = os.path.join(_DEFAULT_CLEANED_DIR, "预处理结果.csv")
    _using_dynamic = False


def is_using_dynamic() -> bool:
    """是否正在使用动态数据"""
    return _using_dynamic


def get_data_mode() -> str:
    """当前数据模式：builtin（内置 3,000 订单）或 uploaded（上传数据）。"""
    return "uploaded" if _using_dynamic else "builtin"


def get_artifacts_dir() -> str:
    """当前看板/报告/数据工作台应读取的产物目录。"""
    return DYNAMIC_DATA_DIR if _using_dynamic else _DEFAULT_DATA_DIR


def get_dataset_label() -> str:
    """当前数据源的展示标签；上传态由 UI 用文件名覆盖。

    初始态若 `default_artifacts` 缺失而回退到 34.5k `baseline_data`，
    标签必须显式降级，不能让界面继续声称「3,000 订单」。
    """
    if _using_dynamic:
        return "上传数据集"
    if os.path.normpath(_DEFAULT_DATA_DIR) == os.path.normpath(DEFAULT_ARTIFACTS_DIR):
        return DEFAULT_DATASET_LABEL
    return "内置演示数据（34,500 行，未生成 3k 产物）"


def get_dataset_snapshot() -> dict:
    """记录当前数据集状态，供管道失败时回滚。"""
    return {
        "using_dynamic": _using_dynamic,
        "dynamic_dir": DYNAMIC_DATA_DIR,
        "active_db_path": _active_db_path,
        "active_metrics_path": _active_metrics_path,
        "default_dir": _DEFAULT_DATA_DIR,
    }


def restore_dataset_snapshot(snapshot: dict) -> None:
    """恢复到快照记录的数据集状态。"""
    global DYNAMIC_DATA_DIR
    if snapshot.get("using_dynamic"):
        DYNAMIC_DATA_DIR = snapshot["dynamic_dir"]
        set_dynamic_data_dir(snapshot["dynamic_dir"])
        set_wide_data_source(
            snapshot["active_db_path"],
            snapshot["active_metrics_path"] or WIDE_METRICS_PATH,
        )
    else:
        reset_builtin_data_source()
        reset_to_default()


# ── LLM Provider（ollama / openai） ──────────────
# ollama = 本地 Ollama；openai = 外部 OpenAI 兼容接口（DeepSeek / 通义 / 硅基流动等）
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "ollama").strip().lower()

OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL", "https://api.deepseek.com")

# DeepSeek 新版模型默认开启思考模式，思考模式下工具调用会返回 400，需显式关闭
OPENAI_DISABLE_THINKING = os.environ.get(
    "OPENAI_DISABLE_THINKING", "1"
).strip().lower() in {"1", "true", "yes", "on"}

# 当前活跃模型名：按 provider 决定默认值，可被 .env 显式覆盖
if LLM_PROVIDER == "openai":
    LLM_MODEL = os.environ.get("OPENAI_MODEL", "deepseek-flash")
else:
    LLM_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:7b")

VLM_MODEL = "llava:7b"             # 多模态视觉模型（阶段 B 再切，本轮不动）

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


# ── 问数数据源（需求 A：换一批电商数据继续问数）──────────────
# 默认问数查内置 ecommerce.db + 5 表受控指标（metrics.json）。上传新电商
# 数据并标准化后，通过 set_wide_data_source 切到「宽表 SQLite + 宽表版
# 指标（wide_metrics.json）」，实现「换数据不换口径」。
_active_db_path = ECOMMERCE_DB_PATH
_active_metrics_path: str | None = None  # None = 默认 5 表 metrics.json


def get_active_db_path() -> str:
    """当前激活的问数数据库路径。"""
    return _active_db_path


def get_active_metrics_path() -> str:
    """当前激活的受控指标文件路径。"""
    return _active_metrics_path or SQL_METRICS_PATH


def set_wide_data_source(db_path: str, metrics_path: str) -> None:
    """切换到宽表数据源（上传新电商数据并标准化后调用）。"""
    global _active_db_path, _active_metrics_path
    _active_db_path = db_path
    _active_metrics_path = metrics_path


def reset_builtin_data_source() -> None:
    """重置到内置电商数据源（ecommerce.db + 5 表指标）。"""
    global _active_db_path, _active_metrics_path
    _active_db_path = ECOMMERCE_DB_PATH
    _active_metrics_path = None


# 宽表数据源的默认落库位置与指标文件（需求 A）
WIDE_METRICS_PATH = os.path.join(BASE_DIR, "knowledge", "wide_metrics.json")
WIDE_DB_PATH = os.path.join(BASE_DIR, "dynamic_data", "current_wide.db")

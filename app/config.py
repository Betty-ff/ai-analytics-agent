"""
AI 智能模块 — 全局配置
支持动态切换数据源（上传新 CSV 后热更新所有路径）
"""
import os
from pathlib import Path

# 加载项目根目录 .env（若存在，用于注入 API Key 等敏感配置）
try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

# ── 路径 ──────────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_DIR = os.path.dirname(BASE_DIR)

# 任务一数据库与 Text-to-SQL 知识文件
ECOMMERCE_DB_PATH = os.environ.get(
    "ECOMMERCE_DB_PATH",
    os.path.join(BASE_DIR, "seeds", "ecommerce.db"),
)
# ── 知识包目录分区（Phase 2：knowledge/{builtin,olist}/） ──
KNOWLEDGE_DIR = os.path.join(BASE_DIR, "knowledge")
KNOWLEDGE_BUILTIN_DIR = os.path.join(KNOWLEDGE_DIR, "builtin")
KNOWLEDGE_OLIST_DIR = os.path.join(KNOWLEDGE_DIR, "olist")


def resolve_knowledge_file(filename: str, schema_pack: str = "builtin") -> str:
    """优先从 knowledge/{schema_pack}/{filename} 解析，兼容回退根目录 knowledge/{filename}。"""
    pack_path = os.path.join(KNOWLEDGE_DIR, schema_pack, filename)
    if os.path.exists(pack_path):
        return pack_path
    builtin_path = os.path.join(KNOWLEDGE_BUILTIN_DIR, filename)
    if schema_pack == "builtin" and os.path.exists(builtin_path):
        return builtin_path
    return os.path.join(KNOWLEDGE_DIR, filename)


SQL_SCHEMA_CONTEXT_PATH = resolve_knowledge_file("schema_context.json")
SQL_METRICS_PATH = resolve_knowledge_file("metrics.json")
SQL_METRIC_ALIASES_PATH = resolve_knowledge_file("metric_aliases.json")
SQL_MEASURES_PATH = resolve_knowledge_file("measures.json")
SQL_DIMENSIONS_PATH = resolve_knowledge_file("dimensions.json")
SQL_SCHEMA_CARD_PATH = resolve_knowledge_file("schema_card.md")
SQL_METRIC_DICTIONARY_PATH = resolve_knowledge_file("task01_metric_dictionary.md")
SQL_ANALYSIS_REPORT_PATH = resolve_knowledge_file("task01_analysis_report.md")
SQL_DATA_LIMITATIONS_PATH = resolve_knowledge_file("data_limitations.md")
SQL_BASELINE_METRICS_PATH = resolve_knowledge_file("baseline_metrics.md")

# 默认种子数据（Step 2 迁入 seeds/，baseline_data/ 已正式退役）
SEEDS_DIR = os.path.join(BASE_DIR, "seeds")
DEFAULT_ARTIFACTS_DIR = os.environ.get(
    "DEFAULT_ARTIFACTS_DIR",
    os.path.join(SEEDS_DIR, "default_artifacts"),
)
DEFAULT_DATASET_LABEL = "内置电商数据（3,000 订单）"


def _resolve_default_data_dir() -> str:
    """统一返回只读种子目录 seeds/default_artifacts。"""
    return DEFAULT_ARTIFACTS_DIR


_DEFAULT_DATA_DIR = _resolve_default_data_dir()
_DEFAULT_CLEANED_DIR = _DEFAULT_DATA_DIR

# ── 运行态统一可写存储根目录（Step 1 收敛） ────────
STORAGE_ROOT = os.environ.get(
    "STORAGE_ROOT",
    os.path.join(BASE_DIR, "storage"),
)
META_DB_PATH = os.environ.get(
    "META_DB_PATH",
    os.path.join(STORAGE_ROOT, "meta", "app_meta.db"),
)
TENANT_WORKSPACES_ROOT = os.path.join(STORAGE_ROOT, "workspaces")
STORAGE_LOGS_DIR = os.path.join(STORAGE_ROOT, "logs")

# 上传新 CSV 后使用的动态数据目录（兼容单机回退模式，收敛至 storage/dynamic）
DYNAMIC_DATA_DIR = os.path.join(STORAGE_ROOT, "dynamic")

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
    """当前数据源的展示标签；上传态由 UI 用文件名覆盖。"""
    if _using_dynamic:
        return "上传数据集"
    if os.path.exists(os.path.join(DEFAULT_ARTIFACTS_DIR, "预处理结果.csv")):
        return DEFAULT_DATASET_LABEL
    return "内置演示数据（未生成默认产物）"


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


# ── LLM Provider（ollama / openai / vllm） ──────────────
# ollama = 本地 Ollama；openai = 外部 OpenAI 兼容接口（DeepSeek / 通义 / 硅基流动等）
# vllm = 本地 vLLM OpenAI 兼容端点（/v1，不注入 DeepSeek 专属 thinking 字段）
from dataclasses import dataclass

LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "ollama").strip().lower()

OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL", "https://api.deepseek.com")
VLLM_BASE_URL = os.environ.get("VLLM_BASE_URL", "http://localhost:8000/v1")
VLLM_MODEL = os.environ.get("VLLM_MODEL", "Qwen/Qwen2.5-7B-Instruct")

# DeepSeek 新版模型默认开启思考模式，思考模式下工具调用会返回 400，需显式关闭
OPENAI_DISABLE_THINKING = os.environ.get(
    "OPENAI_DISABLE_THINKING", "1"
).strip().lower() in {"1", "true", "yes", "on"}

LLM_TIMEOUT_SECONDS = float(os.environ.get("LLM_TIMEOUT_SECONDS", "60.0"))
LLM_MAX_RETRIES = int(os.environ.get("LLM_MAX_RETRIES", "2"))

# 当前活跃模型名：按 provider 决定默认值，可被 .env 显式覆盖
if LLM_PROVIDER == "openai":
    LLM_MODEL = os.environ.get("OPENAI_MODEL", "deepseek-flash")
elif LLM_PROVIDER == "vllm":
    LLM_MODEL = VLLM_MODEL
else:
    LLM_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:7b")


@dataclass(frozen=True)
class LLMConfig:
    """动态解析的 LLM 运行配置，供外部 API 与后续本地部署统一使用。"""

    provider: str
    model: str
    base_url: str
    api_key: str
    disable_thinking: bool
    timeout_seconds: float
    max_retries: int


def get_llm_config(
    *,
    provider: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    disable_thinking: bool | None = None,
    timeout_seconds: float | None = None,
    max_retries: int | None = None,
) -> LLMConfig:
    """从当前环境变量动态读取 LLMConfig，支持参数级覆盖。"""
    resolved_provider = (provider or os.environ.get("LLM_PROVIDER", "ollama")).strip().lower()
    if resolved_provider == "openai":
        resolved_model = model or os.environ.get("OPENAI_MODEL", "deepseek-flash")
        resolved_base = base_url or os.environ.get("OPENAI_BASE_URL", "https://api.deepseek.com")
        resolved_key = api_key if api_key is not None else os.environ.get("OPENAI_API_KEY", "")
    elif resolved_provider == "vllm":
        resolved_model = model or os.environ.get("VLLM_MODEL", "Qwen/Qwen2.5-7B-Instruct")
        resolved_base = base_url or os.environ.get("VLLM_BASE_URL", "http://localhost:8000/v1")
        resolved_key = api_key if api_key is not None else os.environ.get("VLLM_API_KEY", "EMPTY")
    else:
        resolved_model = model or os.environ.get("OLLAMA_MODEL", "qwen2.5:7b")
        resolved_base = base_url or os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
        resolved_key = api_key if api_key is not None else ""

    if disable_thinking is None:
        resolved_disable = os.environ.get("OPENAI_DISABLE_THINKING", "1").strip().lower() in {
            "1", "true", "yes", "on",
        }
    else:
        resolved_disable = bool(disable_thinking)

    resolved_timeout = float(
        timeout_seconds if timeout_seconds is not None else os.environ.get("LLM_TIMEOUT_SECONDS", "60.0")
    )
    resolved_retries = int(
        max_retries if max_retries is not None else os.environ.get("LLM_MAX_RETRIES", "2")
    )
    return LLMConfig(
        provider=resolved_provider,
        model=resolved_model,
        base_url=resolved_base,
        api_key=resolved_key,
        disable_thinking=resolved_disable,
        timeout_seconds=resolved_timeout,
        max_retries=resolved_retries,
    )


@dataclass(frozen=True)
class EmbeddingConfig:
    """动态解析的 Embedding 运行配置（ollama / openai / vllm / hash）。"""

    provider: str
    model: str
    base_url: str
    api_key: str
    timeout_seconds: float


def get_embedding_config(
    *,
    provider: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    timeout_seconds: float | None = None,
) -> EmbeddingConfig:
    resolved_provider = (provider or os.environ.get("EMBEDDING_PROVIDER", "ollama")).strip().lower()
    if resolved_provider in {"openai", "vllm"}:
        default_base = (
            os.environ.get("VLLM_BASE_URL", "http://localhost:8000/v1")
            if resolved_provider == "vllm"
            else os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
        )
        resolved_base = base_url or os.environ.get("EMBEDDING_BASE_URL", default_base)
        resolved_model = model or os.environ.get("EMBEDDING_MODEL", "BAAI/bge-m3")
        resolved_key = (
            api_key
            if api_key is not None
            else os.environ.get(
                "EMBEDDING_API_KEY",
                os.environ.get("VLLM_API_KEY", "EMPTY")
                if resolved_provider == "vllm"
                else os.environ.get("OPENAI_API_KEY", ""),
            )
        )
    elif resolved_provider == "hash":
        resolved_base = ""
        resolved_model = model or "hash-256"
        resolved_key = ""
    else:
        resolved_base = base_url or os.environ.get("EMBEDDING_BASE_URL", os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434"))
        resolved_model = model or os.environ.get("EMBEDDING_MODEL", "bge-m3")
        resolved_key = ""

    resolved_timeout = float(
        timeout_seconds if timeout_seconds is not None else os.environ.get("EMBEDDING_TIMEOUT_SECONDS", "60.0")
    )
    return EmbeddingConfig(
        provider=resolved_provider,
        model=resolved_model,
        base_url=resolved_base,
        api_key=resolved_key,
        timeout_seconds=resolved_timeout,
    )


@dataclass(frozen=True)
class VLMConfig:
    """动态解析的多模态视觉模型配置（vllm / openai / ollama）。"""

    provider: str
    model: str
    base_url: str
    api_key: str
    timeout_seconds: float


def get_vlm_config(
    *,
    provider: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    timeout_seconds: float | None = None,
) -> VLMConfig:
    resolved_provider = (provider or os.environ.get("VLM_PROVIDER", "ollama")).strip().lower()
    if resolved_provider in {"openai", "vllm"}:
        default_base = (
            os.environ.get("VLLM_BASE_URL", "http://localhost:8000/v1")
            if resolved_provider == "vllm"
            else os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
        )
        resolved_base = base_url or os.environ.get("VLM_BASE_URL", default_base)
        resolved_model = model or os.environ.get("VLM_MODEL", "Qwen/Qwen2.5-VL-7B-Instruct")
        resolved_key = (
            api_key
            if api_key is not None
            else os.environ.get(
                "VLM_API_KEY",
                os.environ.get("VLLM_API_KEY", "EMPTY")
                if resolved_provider == "vllm"
                else os.environ.get("OPENAI_API_KEY", ""),
            )
        )
    else:
        resolved_base = base_url or os.environ.get("VLM_BASE_URL", os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434"))
        resolved_model = model or os.environ.get("VLM_MODEL", "llava:7b")
        resolved_key = ""

    resolved_timeout = float(
        timeout_seconds if timeout_seconds is not None else os.environ.get("VLM_TIMEOUT_SECONDS", "60.0")
    )
    return VLMConfig(
        provider=resolved_provider,
        model=resolved_model,
        base_url=resolved_base,
        api_key=resolved_key,
        timeout_seconds=resolved_timeout,
    )


VLM_MODEL = os.environ.get("VLM_MODEL", "llava:7b")

# ── Phase 3 生产运行、FastAPI 与存储配置 ────────────
APP_ENV = os.environ.get("APP_ENV", "development").strip().lower()
CORS_ALLOWED_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "CORS_ALLOWED_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://127.0.0.1:8000",
    ).split(",")
    if o.strip()
]
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "50"))
LLM_MAX_CONCURRENCY = int(os.environ.get("LLM_MAX_CONCURRENCY", "4"))
JOB_BACKEND = os.environ.get("JOB_BACKEND", "thread").strip().lower()
MAX_CONCURRENT_AUTOML_JOBS = int(os.environ.get("MAX_CONCURRENT_AUTOML_JOBS", "2"))
STORAGE_BACKEND = os.environ.get("STORAGE_BACKEND", "local").strip().lower()
ARTIFACT_CACHE_MAX_MB = int(os.environ.get("ARTIFACT_CACHE_MAX_MB", "1024"))

# ── Agent ─────────────────────────────────────────
AGENT_TEMPERATURE = 0.1           # 低温度保证稳定输出
AGENT_MAX_ITERATIONS = 5          # 最多推理轮数

# ── 企业级会话与配额配置 ──────────────────────────
MAX_CONVERSATIONS_PER_USER = int(os.environ.get("MAX_CONVERSATIONS_PER_USER", "50"))
MAX_MESSAGES_PER_CONVERSATION = int(os.environ.get("MAX_MESSAGES_PER_CONVERSATION", "200"))
MAX_HISTORY_TURNS = int(os.environ.get("MAX_HISTORY_TURNS", "6"))
CHAT_HISTORY_RETENTION_DAYS = int(os.environ.get("CHAT_HISTORY_RETENTION_DAYS", "0"))  # 0=永久保留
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
WIDE_METRICS_PATH = resolve_knowledge_file("wide_metrics.json")
WIDE_DB_PATH = os.path.join(DYNAMIC_DATA_DIR, "current_wide.db")

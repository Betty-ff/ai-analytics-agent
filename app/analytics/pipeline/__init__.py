"""自动化数据管道子包。"""
from app.analytics.pipeline.detector import (
    SUBSTR_MIN_LEN,
    _TOKEN_SPLIT,
    _compact,
    detect_columns,
    detect_columns_report,
    detect_columns_with_confidence,
    match_score,
)
from app.analytics.pipeline.forecast import forecast_gmv_series
from app.analytics.pipeline.patterns import (
    CLASSIFICATION_COLUMNS,
    COLUMN_PATTERNS,
    CRITICAL_COLUMNS,
    RFM_COLUMNS,
    _RETURN_FALSE,
    _RETURN_TRUE,
    _SkipModelTraining,
    normalize_return_series,
)
from app.analytics.pipeline.preprocess import auto_preprocess, profit_is_available
from app.analytics.pipeline.rfm import compute_rfm
from app.analytics.pipeline.runner import (
    collect_model_warnings,
    pipeline_summary,
    run_full_pipeline,
)
from app.analytics.pipeline.trainer import (
    _AUTOML_FIT_LOCK,
    _get_automl_fit_lock,
    train_automl_models,
)

__all__ = [
    "COLUMN_PATTERNS",
    "CRITICAL_COLUMNS",
    "RFM_COLUMNS",
    "CLASSIFICATION_COLUMNS",
    "_SkipModelTraining",
    "_RETURN_TRUE",
    "_RETURN_FALSE",
    "normalize_return_series",
    "SUBSTR_MIN_LEN",
    "_TOKEN_SPLIT",
    "_compact",
    "match_score",
    "detect_columns",
    "detect_columns_report",
    "detect_columns_with_confidence",
    "auto_preprocess",
    "profit_is_available",
    "compute_rfm",
    "_AUTOML_FIT_LOCK",
    "_get_automl_fit_lock",
    "train_automl_models",
    "run_full_pipeline",
    "collect_model_warnings",
    "pipeline_summary",
    "forecast_gmv_series",
]

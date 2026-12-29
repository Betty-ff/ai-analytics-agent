"""LangChain tool wrapper for read-only ecommerce database questions."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from langchain_core.tools import StructuredTool

from .entity_linking import has_filter_entity_match, link_question_entities
from .metric_router import MetricRouterError, run_metric_question_with_router
from .ollama_model import OllamaModelError
from .orchestrator import run_text_to_sql
from .semantic_layer import compile_query_plan_sql, run_semantic_query, validate_query_plan
from .sql_guard import SQLGuardError
from .text_to_sql import TextToSQLParseError


def create_sql_query_tool(
    db_path: str | Path | Callable[[], str],
    schema_card: str | Callable[[], str],
    model_callable: Any,
    *,
    max_rows: int = 100,
    timeout_seconds: float = 20.0,
    metrics: Sequence[Mapping[str, Any]] | Callable[[], Sequence[Mapping[str, Any]]] | None = None,
    measures: Sequence[Mapping[str, Any]] | Callable[[], Sequence[Mapping[str, Any]] | None] | None = None,
    dimensions: Sequence[Mapping[str, Any]] | Callable[[], Sequence[Mapping[str, Any]] | None] | None = None,
    schema_pack: str = "builtin",
    verified_query_resolver: Callable[[str], Mapping[str, Any] | None] | None = None,
    enable_entity_linking: bool = True,
) -> StructuredTool:
    """Create an Agent tool that answers questions through guarded SQL.

    ``db_path`` / ``schema_card`` / ``metrics`` / ``measures`` / ``dimensions``
    支持传可调用对象（getter），用于「换一批电商数据继续问数」：每次查询时
    动态读取当前激活的数据源、Schema 和受控指标，而非在创建工具时一次性绑死。

    路由顺序：L0 verified_query → L1 metric_layer → L2 semantic_layer → L3 text_to_sql。
    """

    def _resolve_db() -> str:
        return db_path() if callable(db_path) else str(db_path)

    def _resolve_schema() -> str:
        return schema_card() if callable(schema_card) else schema_card

    def _resolve_metrics() -> Sequence[Mapping[str, Any]] | None:
        if metrics is None:
            return None
        return metrics() if callable(metrics) else metrics

    def _resolve_measures() -> Sequence[Mapping[str, Any]] | None:
        if measures is None:
            return None
        return measures() if callable(measures) else measures

    def _resolve_dimensions() -> Sequence[Mapping[str, Any]] | None:
        if dimensions is None:
            return None
        return dimensions() if callable(dimensions) else dimensions

    def query_ecommerce_database(question: str) -> str:
        active_db = _resolve_db()
        active_metrics = _resolve_metrics()
        active_measures = _resolve_measures()
        active_dimensions = _resolve_dimensions()
        active_schema = _resolve_schema()
        try:
            # L0: 已验证问答模板（高置信安全命中，0 次额外 LLM 调用）
            if verified_query_resolver is not None:
                try:
                    vq_result = verified_query_resolver(question)
                except Exception:
                    vq_result = None
                if isinstance(vq_result, Mapping) and vq_result.get("status") == "ok":
                    return _to_json(
                        {
                            **vq_result,
                            "source": "verified_query",
                        }
                    )

            # 轻量实体值链接（仅基于当前活动 DB 实际枚举值）
            entity_links = []
            entity_filter = False
            if enable_entity_linking:
                try:
                    entity_links = link_question_entities(
                        question,
                        active_db,
                        schema_pack=schema_pack,
                    )
                    entity_filter = has_filter_entity_match(entity_links, question)
                except Exception:
                    entity_links = []
                    entity_filter = False

            # L1: 受控固定指标层
            if active_metrics:
                metric_result = run_metric_question_with_router(
                    question,
                    active_metrics,
                    active_db,
                    model_callable,
                    max_rows=max_rows,
                    timeout_seconds=timeout_seconds,
                    has_entity_filter=entity_filter,
                )
                if metric_result.get("status") != "unsupported":
                    return _to_json(
                        {
                            **metric_result,
                            "source": "metric_layer",
                        }
                    )

            # L2: 白名单组合引擎（已放开 builtin / olist / custom 宽表）
            if active_measures and active_dimensions:
                semantic_result = run_semantic_query(
                    question,
                    model_callable,
                    active_db,
                    measures=active_measures,
                    dimensions=active_dimensions,
                    max_rows=max_rows,
                    timeout_seconds=timeout_seconds,
                    schema_pack=schema_pack,
                    has_entity_filter=entity_filter,
                )
                if semantic_result.get("status") != "unsupported":
                    return _to_json(
                        {
                            **semantic_result,
                            "source": "semantic_layer",
                        }
                    )

            # L3: 受控只读 Text-to-SQL（注入实体值链接提示 + 语义验证重试）
            result = run_text_to_sql(
                question,
                active_schema,
                active_db,
                model_callable,
                max_rows=max_rows,
                timeout_seconds=timeout_seconds,
                schema_pack=schema_pack,
                enable_entity_linking=enable_entity_linking,
                entity_links=entity_links if enable_entity_linking else None,
            )
            return _to_json(
                {
                    **result,
                    "source": "text_to_sql",
                    "metric_id": None,
                    "metric_name": None,
                }
            )
        except TextToSQLParseError as exc:
            return _error_json("parse_error", str(exc))
        except SQLGuardError as exc:
            return _error_json("sql_guard_error", str(exc))
        except OllamaModelError as exc:
            return _error_json("model_error", str(exc))
        except MetricRouterError as exc:
            return _error_json("metric_router_error", str(exc))
        except Exception as exc:
            return _error_json("tool_error", str(exc))

    return StructuredTool.from_function(
        func=query_ecommerce_database,
        name="query_ecommerce_database",
        description=(
            "查询电商 SQLite 数据库。适用于金额、订单、客户、商品、退货等"
            "结构化数据问题。优先使用受控指标，未命中时回退到只读"
            "Text-to-SQL。question 参数必须是用户原始完整中文问题，"
            "不得传 SQL，不得把用户问题改写成查询语句。"
        ),
    )


def _error_json(error_type: str, message: str) -> str:
    return _to_json(
        {
            "status": "error",
            "error_type": error_type,
            "message": message,
        }
    )


def _to_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


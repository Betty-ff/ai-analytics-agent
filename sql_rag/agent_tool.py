"""LangChain tool wrapper for read-only ecommerce database questions."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from langchain_core.tools import StructuredTool

from .ollama_model import OllamaModelError
from .orchestrator import run_text_to_sql
from .sql_guard import SQLGuardError
from .text_to_sql import TextToSQLParseError


def create_sql_query_tool(
    db_path: str | Path,
    schema_card: str,
    model_callable: Any,
    *,
    max_rows: int = 100,
    timeout_seconds: float = 20.0,
) -> StructuredTool:
    """Create an Agent tool that answers questions through guarded SQL."""

    def query_ecommerce_database(question: str) -> str:
        try:
            result = run_text_to_sql(
                question,
                schema_card,
                db_path,
                model_callable,
                max_rows=max_rows,
                timeout_seconds=timeout_seconds,
            )
            return _to_json(result)
        except TextToSQLParseError as exc:
            return _error_json("parse_error", str(exc))
        except SQLGuardError as exc:
            return _error_json("sql_guard_error", str(exc))
        except OllamaModelError as exc:
            return _error_json("model_error", str(exc))
        except Exception as exc:
            return _error_json("tool_error", str(exc))

    return StructuredTool.from_function(
        func=query_ecommerce_database,
        name="query_ecommerce_database",
        description=(
            "查询电商 SQLite 数据库。适用于金额、订单、客户、商品、退货等"
            "结构化数据问题。输入必须是完整中文问题。"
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


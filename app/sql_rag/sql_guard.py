"""Read-only SQLite execution with layered SQL guardrails."""

from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Sequence


class SQLGuardError(ValueError):
    """Raised when SQL is unsafe, malformed, or cannot be executed read-only."""


_READ_ONLY_KEYWORDS = {"SELECT", "WITH"}
_WRITE_KEYWORDS = {
    "ALTER",
    "ATTACH",
    "CREATE",
    "DELETE",
    "DETACH",
    "DROP",
    "INSERT",
    "PRAGMA",
    "REPLACE",
    "UPDATE",
    "VACUUM",
}
_DENIED_FUNCTIONS = {"load_extension", "readfile", "writefile"}
_SYSTEM_TABLE_PREFIXES = ("sqlite_",)


def validate_readonly_sql(sql: str) -> str:
    """Validate that SQL is one statement with a read-only starting keyword."""
    if not isinstance(sql, str) or not sql.strip():
        raise SQLGuardError("SQL 不能为空")
    if "\x00" in sql:
        raise SQLGuardError("SQL 包含非法空字符")

    statements = _split_statements(sql)
    if len(statements) != 1:
        raise SQLGuardError("只允许执行一条 SQL 语句")

    normalized = statements[0].strip()
    first_keyword = _first_keyword(normalized)
    if first_keyword in _WRITE_KEYWORDS:
        raise SQLGuardError(f"只读护栏拒绝 {first_keyword} 操作")
    if first_keyword not in _READ_ONLY_KEYWORDS:
        raise SQLGuardError("只读护栏仅允许 SELECT 或 WITH 查询")

    for table in _referenced_tables(normalized):
        if table.startswith(_SYSTEM_TABLE_PREFIXES):
            raise SQLGuardError(f"只读护栏拒绝访问系统表: {table}")

    return normalized


def execute_readonly_query(
    db_path: str | Path,
    sql: str,
    *,
    max_rows: int = 100,
    timeout_seconds: float = 2.0,
) -> dict[str, Any]:
    """Execute one read-only SQLite query and return structured results."""
    if max_rows < 1:
        raise ValueError("max_rows 必须大于 0")
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds 必须大于 0")

    normalized = validate_readonly_sql(sql)
    normalized = _ensure_limit(normalized, max_rows)
    path = Path(db_path).expanduser().resolve()
    if not path.is_file():
        raise SQLGuardError(f"数据库文件不存在: {path}")

    connection: sqlite3.Connection | None = None
    try:
        connection = sqlite3.connect(
            f"{path.as_uri()}?mode=ro",
            uri=True,
            timeout=timeout_seconds,
        )
        connection.execute("PRAGMA query_only = ON")
        # 强制临时排序/GROUP BY/DISTINCT B-tree 使用内存，避免 Windows 临时目录受限时触发 unable to open database file
        connection.execute("PRAGMA temp_store = MEMORY")
        connection.set_authorizer(_authorizer)
        deadline = time.monotonic() + timeout_seconds
        connection.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)

        cursor = connection.execute(normalized)
        columns = [description[0] for description in cursor.description or []]
        fetched = cursor.fetchmany(max_rows + 1)
        truncated = len(fetched) > max_rows
        rows: Sequence[tuple[Any, ...]] = fetched[:max_rows]
        return {
            "columns": columns,
            "rows": list(rows),
            "truncated": truncated,
            "row_count": len(rows),
        }
    except sqlite3.Error as exc:
        raise SQLGuardError(f"SQL 被只读护栏拒绝或执行失败: {exc}") from exc
    finally:
        if connection is not None:
            connection.set_progress_handler(None, 0)
            connection.set_authorizer(None)
            connection.close()


def _split_statements(sql: str) -> list[str]:
    """Split SQL on complete semicolons without breaking quoted semicolons."""
    statements: list[str] = []
    buffer: list[str] = []

    for char in sql:
        buffer.append(char)
        if char != ";":
            continue

        candidate = "".join(buffer)
        if sqlite3.complete_statement(candidate):
            if candidate.strip(" \t\r\n;"):
                statements.append(candidate.strip())
            buffer.clear()

    remainder = "".join(buffer).strip()
    if remainder.strip(" \t\r\n;"):
        statements.append(remainder)

    return statements


def _first_keyword(sql: str) -> str:
    """Return the first keyword after leading SQL comments."""
    index = 0
    length = len(sql)

    while index < length:
        while index < length and sql[index].isspace():
            index += 1

        if sql.startswith("--", index):
            newline = sql.find("\n", index + 2)
            if newline == -1:
                return ""
            index = newline + 1
            continue

        if sql.startswith("/*", index):
            end = sql.find("*/", index + 2)
            if end == -1:
                return ""
            index = end + 2
            continue

        break

    match = re.match(r"[A-Za-z_]+", sql[index:])
    return match.group(0).upper() if match else ""


_CTE_DEFINITION = re.compile(
    r"\bwith\s+([a-zA-Z_][a-zA-Z0-9_]*)\s+as\s*\(", re.IGNORECASE
)
_TABLE_REFERENCE = re.compile(
    r"\b(?:from|join)\s+([a-zA-Z_][a-zA-Z0-9_.]*)", re.IGNORECASE
)
_LIMIT_PATTERN = re.compile(r"\blimit\s+\d+", re.IGNORECASE)


def _referenced_tables(sql: str) -> set[str]:
    """提取 FROM/JOIN 引用的表名（排除 CTE 临时名）。"""
    cte_names = {m.group(1).lower() for m in _CTE_DEFINITION.finditer(sql)}
    tables: set[str] = set()
    for match in _TABLE_REFERENCE.finditer(sql):
        name = match.group(1).lower()
        if "." in name:
            name = name.rsplit(".", 1)[-1]
        tables.add(name)
    return tables - cte_names


def _ensure_limit(sql: str, max_rows: int) -> str:
    """给无 LIMIT 的顶层查询追加 LIMIT，防止全表扫描。

    追加 ``max_rows + 1`` 行，既让 SQLite 提前停止扫描（性能收益），
    又保留「多取一行」用于判断结果是否被截断。
    """
    if _LIMIT_PATTERN.search(sql):
        return sql
    return f"{sql.rstrip().rstrip(';')} LIMIT {max_rows + 1}"


def _authorizer(
    action: int,
    arg1: str | None,
    arg2: str | None,
    db_name: str | None,
    trigger: str | None,
) -> int:
    """Allow only read-oriented SQLite actions."""
    allowed_actions = {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
    }
    if hasattr(sqlite3, "SQLITE_RECURSIVE"):
        allowed_actions.add(sqlite3.SQLITE_RECURSIVE)

    if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in _DENIED_FUNCTIONS:
        return sqlite3.SQLITE_DENY
    if action in allowed_actions:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


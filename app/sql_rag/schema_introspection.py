"""Runtime schema introspection for uploaded wide tables.

The built-in ``knowledge/schema_context.json`` describes the five-table
ecommerce database.  Uploaded CSVs are standardized into a single wide
``sales`` table, so Text-to-SQL must see that table's actual columns instead
of the stale five-table schema.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path


def _quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def build_schema_context(db_path: str | Path, table: str = "sales") -> str:
    """Return a JSON schema card for the active SQLite database.

    If ``table`` does not exist, the first user table is used.  The output
    follows the same top-level shape as ``knowledge/schema_context.json`` so
    the Text-to-SQL prompt can treat both interchangeably.
    """
    db_path = str(db_path)
    conn = sqlite3.connect(db_path)
    try:
        names = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        if not names:
            raise ValueError(f"数据库中没有可用表: {db_path}")
        selected = table if table in names else names[0]

        info = conn.execute(
            f"PRAGMA table_info({_quote_ident(selected)})"
        ).fetchall()
        if not info:
            raise ValueError(f"表 {selected} 没有字段: {db_path}")

        columns: dict[str, str] = {}
        for _cid, name, dtype, notnull, default, pk in info:
            desc = (dtype or "TEXT").upper()
            if pk:
                desc += "; primary key"
            if notnull:
                desc += "; not null"
            columns[name] = desc

        sample_rows = conn.execute(
            f"SELECT * FROM {_quote_ident(selected)} LIMIT 3"
        ).fetchall()
        sample = [
            {name: row[idx] for idx, (_, name, *_rest) in enumerate(info)}
            for row in sample_rows
        ]

        date_cols = [
            c for c in columns
            if any(k in c.lower() for k in ("date", "time", "日期", "时间"))
        ]
        amount_cols = [
            c for c in columns
            if any(k in c.lower() for k in ("amount", "sales", "金额", "销售额"))
        ]

        rules = [
            "只使用本文件 tables 中明确列出的当前字段，不要引用未列出的字段。",
            f"当前数据只有一张宽表 {selected}，不要尝试 JOIN 其他表。",
            "订单数使用 COUNT(DISTINCT order_id)（若存在 order_id）。",
            "日期过滤优先使用 order_date 列。",
        ]
        if amount_cols:
            rules.append(f"金额字段：{', '.join(amount_cols)}。")
        if "order_id" in columns:
            rules.append(
                "数据粒度：一行一条订单明细（order_id × 商品），同一 order_id 可能有多行。"
                "涉及「订单级」金额/数量条件（如「销售额超过 X 的订单数」「每单平均金额」）"
                "必须先 GROUP BY order_id 聚合求和，再筛选或计数，不能在明细行上直接 WHERE 金额。"
            )

        examples = []
        if "order_id" in columns:
            examples.append(
                {
                    "question": "一共有多少笔订单？",
                    "sql": f"SELECT COUNT(DISTINCT order_id) AS order_count FROM {selected};",
                }
            )
            if amount_cols:
                examples.append(
                    {
                        "question": f"销售额超过 500 元的订单有多少笔？",
                        "sql": (
                            f"SELECT COUNT(*) AS order_count FROM "
                            f"(SELECT order_id FROM {selected} GROUP BY order_id "
                            f"HAVING SUM({amount_cols[0]}) > 500);"
                        ),
                    }
                )
        if date_cols and amount_cols:
            examples.append(
                {
                    "question": "按月统计销售额。",
                    "sql": (
                        f"SELECT substr({date_cols[0]}, 1, 7) AS month, "
                        f"ROUND(SUM({amount_cols[0]}), 2) AS total_amount "
                        f"FROM {selected} GROUP BY month ORDER BY month;"
                    ),
                }
            )

        payload = {
            "database": {
                "type": "SQLite",
                "purpose": "上传的电商宽表分析",
                "rules": rules,
            },
            "tables": {
                selected: {
                    "grain": (
                        "一行一条订单明细（order_id × 商品）。同一 order_id 可能有多行，"
                        "「订单级」金额或计数必须先 GROUP BY order_id 聚合，再筛选或计数。"
                    ),
                    "columns": columns,
                }
            },
            "relationships": [],
            "few_shot_examples": examples,
            "sample_rows": sample,
        }
        return json.dumps(payload, ensure_ascii=False, indent=2, default=str)
    finally:
        conn.close()

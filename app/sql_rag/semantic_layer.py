"""Semantic layer: LLM 拆解「度量×维度×聚合」→ 白名单校验 → 引擎拼 SQL → 只读执行.

职责边界（对应组合引擎改造方案）：
- LLM 只输出 measure_id / dimension_id / aggregation 三个 ID，不生成任何 SQL。
- SQL 由本模块按白名单拼接，口径只在 measures.json 的 `agg` 字段写一次，永不被模型改写。
- 派生度量（derived=true）不参与自由组合，走固定指标路由（metric_router）。
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from .query_tool import run_approved_sql
from .metric_router import (
    _has_extra_filter,
    _has_specific_dimension_value,
    _parse_rank_n,
)


class SemanticLayerError(ValueError):
    """Raised when the decomposed intent fails allowlist validation."""


# 聚合白名单：full = 全量分组，top1 = 取最高/最大/最多的一项
VALID_AGGREGATIONS = ("full", "top1")

# 有效订单过滤的 WHERE 子句按语义包区分（measure.valid_filter_sql 优先）
_VALID_ORDER_FILTER = "o.status IN ('completed', 'paid')"
_VALID_ORDER_FILTER_BY_PACK: dict[str, str] = {
    "builtin": _VALID_ORDER_FILTER,
    "olist": "o.order_status = 'delivered'",
    "custom": "",
}


def _resolve_valid_filter_sql(measure: Mapping[str, Any], schema_pack: str = "builtin") -> str:
    if not measure.get("valid_filter"):
        return ""
    explicit = measure.get("valid_filter_sql")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    pack = (schema_pack or "builtin").strip().lower()
    return _VALID_ORDER_FILTER_BY_PACK.get(pack, "")


def _exceeds_semantic_layer(question: str, *, has_entity_filter: bool = False) -> str | None:
    """返回超出语义层能力的原因，None 表示可以尝试拆解。

    语义层只支持「度量 × 分组维度 × (full|top1)」的固定组合，无法表达：
    1. 时间/数值区间等额外筛选条件；
    2. 具体维度取值（如「广州」「家居」或实体值链接命中的取值）——语义层没有参数化过滤；
    3. top-N（N≠1）——聚合白名单只有 full 和 top1。
    这三类问题应下放 Text-to-SQL。这里是代码级兜底：提示词里虽已写
    UNSUPPORTED 规则，但 LLM 仍可能忽略（曾把「广州top10商品」拆成
    units_sold×product×top1），所以不能只靠模型自觉。
    """
    if _has_extra_filter(question):
        return "问题带时间/数值等额外筛选条件"
    if _has_specific_dimension_value(question) or has_entity_filter:
        return "问题带具体维度取值（如广州/家居）"
    rank_n = _parse_rank_n(question)
    if rank_n is not None and rank_n != 1:
        return f"问题要求 top-{rank_n}，语义层只支持 top1"
    return None


def load_measures(path: str | Path | None = None) -> list[Mapping[str, Any]]:
    """Load measures.json (默认从 config.SQL_MEASURES_PATH)."""
    if path is None:
        from app.config import SQL_MEASURES_PATH

        path = SQL_MEASURES_PATH
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_dimensions(path: str | Path | None = None) -> list[Mapping[str, Any]]:
    """Load dimensions.json (默认从 config.SQL_DIMENSIONS_PATH)."""
    if path is None:
        from app.config import SQL_DIMENSIONS_PATH

        path = SQL_DIMENSIONS_PATH
    return json.loads(Path(path).read_text(encoding="utf-8"))


def build_decompose_prompt(
    question: str,
    measures: Sequence[Mapping[str, Any]],
    dimensions: Sequence[Mapping[str, Any]],
) -> str:
    """Build a prompt that asks only for three IDs, never SQL."""
    measure_catalog = [
        {
            "id": m["id"],
            "name": m["name"],
            "description": m.get("description", ""),
            "allowed_dimensions": m.get("allowed_dimensions", []),
        }
        for m in measures
        if not m.get("derived")
    ]
    dimension_catalog = [
        {
            "id": d["id"],
            "name": d["name"],
            "description": d.get("description", ""),
        }
        for d in dimensions
    ]
    return f"""你是电商指标拆解器。

请把用户问题拆解为「度量 + 维度 + 聚合」三要素。不要生成 SQL，不要解释。

度量目录（选择 measure_id）：
{json.dumps(measure_catalog, ensure_ascii=False, indent=2)}

维度目录（选择 dimension_id；问题没有「按…分组」时用 null）：
{json.dumps(dimension_catalog, ensure_ascii=False, indent=2)}

聚合（仅当选择了维度时才填）：
- full：全量分组（「各…」「每个…」「…分布」）
- top1：取最高/最大/最多的一项（「最高」「最大」「最多」）

规则：
- 只输出 JSON 对象：{{"measure_id": "<id>", "dimension_id": "<id 或 null>", "aggregation": "<full 或 top1 或 null>"}}
- 维度只能从该度量的 allowed_dimensions 里选。
- 本引擎只支持「度量 + 分组维度 + 聚合」的组合，不支持时间范围、特定城市、金额区间等额外筛选条件。若问题带有这类筛选（例如「2020 年的订单数」），只输出 UNSUPPORTED。
- 客单价、退货率、退款率、复购客户数属于派生指标（多步计算），不参与本引擎组合。若问题涉及这些派生指标（例如「客单价最高的品类」），只输出 UNSUPPORTED。
- 若问题无法用目录拆解，只输出 UNSUPPORTED。

用户问题 JSON：
{json.dumps(question, ensure_ascii=False)}
"""


def parse_semantic_output(model_output: str) -> dict[str, Any] | None:
    """Parse the model's decomposition into a raw intent dict.

    Returns None when the model says UNSUPPORTED. Raises SemanticLayerError
    when the output is structurally unusable. Allowlist checks happen later
    in validate_semantic_intent.
    """
    if not isinstance(model_output, str) or not model_output.strip():
        raise SemanticLayerError("拆解输出不能为空")

    text = model_output.strip()
    if text.startswith("```"):
        text = re.sub(
            r"^```(?:json)?\s*|\s*```$",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()

    if text.upper() == "UNSUPPORTED":
        return None

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SemanticLayerError(f"拆解输出不是合法 JSON: {exc}") from exc

    if not isinstance(parsed, dict):
        raise SemanticLayerError("拆解输出必须是 JSON 对象")

    measure_id = parsed.get("measure_id")
    if not isinstance(measure_id, str) or not measure_id.strip():
        raise SemanticLayerError("拆解输出缺少 measure_id")

    dimension_id = parsed.get("dimension_id")
    if dimension_id is not None and not isinstance(dimension_id, str):
        raise SemanticLayerError("dimension_id 必须是字符串或 null")

    aggregation = parsed.get("aggregation")
    if aggregation is not None and not isinstance(aggregation, str):
        raise SemanticLayerError("aggregation 必须是字符串或 null")

    return {
        "measure_id": measure_id.strip(),
        "dimension_id": dimension_id.strip() if isinstance(dimension_id, str) else None,
        "aggregation": aggregation.strip() if isinstance(aggregation, str) else None,
    }


def validate_semantic_intent(
    intent: Mapping[str, Any] | None,
    measures: Sequence[Mapping[str, Any]],
    dimensions: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Allowlist-check a decomposed intent and return resolved objects.

    Returns::

        {
            "measure": <measures 中的度量对象>,
            "dimension": <dimensions 中的维度对象> 或 None,
            "aggregation": "full" | "top1" | None,
        }

    Raises SemanticLayerError on any allowlist violation. This is the security
    boundary: the model may propose arbitrary IDs, but only registered
    measure/dimension/aggregation IDs — and only legal measure×dimension
    combinations — survive.
    """
    if intent is None:
        raise SemanticLayerError("LLM 未拆解出任何指标（UNSUPPORTED）")

    measure_id = intent.get("measure_id")
    dimension_id = intent.get("dimension_id")
    aggregation = intent.get("aggregation")

    measure = _find_by_id(measures, measure_id)
    if measure is None:
        raise SemanticLayerError(f"未知度量: {measure_id}")

    if measure.get("derived"):
        raise SemanticLayerError(
            f"派生度量 {measure_id} 不参与自由组合，应走固定指标路由"
        )

    allowed_dimensions = set(measure.get("allowed_dimensions", []))
    dimension: Mapping[str, Any] | None = None
    if dimension_id is not None:
        dimension = _find_by_id(dimensions, dimension_id)
        if dimension is None:
            raise SemanticLayerError(f"未知维度: {dimension_id}")
        if dimension_id not in allowed_dimensions:
            raise SemanticLayerError(
                f"维度 {dimension_id} 不在度量 {measure_id} 的 allowed_dimensions 内"
            )

    if dimension is None:
        normalized_aggregation = None
    else:
        if aggregation not in VALID_AGGREGATIONS:
            raise SemanticLayerError(f"非法聚合: {aggregation}")
        normalized_aggregation = aggregation

    return {
        "measure": measure,
        "dimension": dimension,
        "aggregation": normalized_aggregation,
    }


def build_sql(validated: Mapping[str, Any], *, schema_pack: str = "builtin") -> str:
    """Assemble a read-only SQL statement from a validated intent.

    ``validated`` must be the dict returned by validate_semantic_intent.
    """
    measure = validated["measure"]
    dimension = validated["dimension"]
    aggregation = validated["aggregation"]

    if dimension is None:
        select_clause = f"{measure['agg']} AS {measure['id']}"
    else:
        select_clause = (
            f"{dimension['select_col']} AS {dimension['label']}, "
            f"{measure['agg']} AS {measure['id']}"
        )

    join_clause = ""
    if dimension is not None:
        for join in dimension.get("joins", {}).get(measure["fact"], []):
            join_clause += f" {join}"

    where_clause = ""
    valid_filter_sql = _resolve_valid_filter_sql(measure, schema_pack=schema_pack)
    if valid_filter_sql:
        where_clause = f" WHERE {valid_filter_sql}"

    group_clause = ""
    order_clause = ""
    limit_clause = ""
    if dimension is not None:
        group_clause = f" GROUP BY {dimension['group_by']}"
        if aggregation == "top1":
            order_clause = f" ORDER BY {measure['id']} DESC"
            limit_clause = " LIMIT 1"
        else:
            order_clause = f" ORDER BY {dimension['order_col']}"

    return (
        f"SELECT {select_clause} FROM {measure['from']}"
        f"{join_clause}{where_clause}{group_clause}{order_clause}{limit_clause};"
    )


def build_wide_semantic_catalog(
    db_path: str | Path,
    table: str = "sales",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Introspect an uploaded wide SQLite table and build dynamic L2 measures/dimensions."""
    try:
        path = Path(db_path).expanduser().resolve()
        if not path.is_file():
            return [], []
    except OSError:
        return [], []

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=2.0)
        conn.execute("PRAGMA query_only = ON")
        table_names = [
            str(r[0])
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        if not table_names:
            return [], []
        selected = table if table in table_names else table_names[0]
        q_table = '"' + selected.replace('"', '""') + '"'
        cols = {str(r[1]) for r in conn.execute(f"PRAGMA table_info({q_table})").fetchall()}
    except sqlite3.Error:
        return [], []
    finally:
        if conn is not None:
            conn.close()

    if not cols:
        return [], []

    dimensions: list[dict[str, Any]] = []
    if "category" in cols:
        dimensions.append(
            {
                "id": "category",
                "name": "品类",
                "description": f"商品品类（{selected}.category）。",
                "table": selected,
                "select_col": "category",
                "group_by": "category",
                "order_col": "category",
                "label": "category",
                "joins": {selected: []},
                "keywords": ["品类", "类别", "分类", "各品类"],
            }
        )
    if "region" in cols:
        dimensions.append(
            {
                "id": "region",
                "name": "地区",
                "description": f"地区/城市（{selected}.region）。",
                "table": selected,
                "select_col": "region",
                "group_by": "region",
                "order_col": "region",
                "label": "region",
                "joins": {selected: []},
                "keywords": ["地区", "区域", "各地区", "哪个地区"],
            }
        )
    if "order_date" in cols:
        dimensions.append(
            {
                "id": "month",
                "name": "月份",
                "description": f"订单月份（{selected}.order_date 的 YYYY-MM）。",
                "table": selected,
                "select_col": "substr(order_date, 1, 7)",
                "group_by": "substr(order_date, 1, 7)",
                "order_col": "substr(order_date, 1, 7)",
                "label": "month",
                "joins": {selected: []},
                "keywords": ["月份", "各月", "每月", "月度", "按月"],
            }
        )
    if "product_id" in cols:
        dimensions.append(
            {
                "id": "product",
                "name": "商品",
                "description": f"商品标识（{selected}.product_id）。",
                "table": selected,
                "select_col": "product_id",
                "group_by": "product_id",
                "order_col": "product_id",
                "label": "product_id",
                "joins": {selected: []},
                "keywords": ["商品", "哪个商品", "产品"],
            }
        )
    if "returned" in cols:
        dimensions.append(
            {
                "id": "returned",
                "name": "退货状态",
                "description": f"是否退货（{selected}.returned，0/1）。",
                "table": selected,
                "select_col": "returned",
                "group_by": "returned",
                "order_col": "returned",
                "label": "returned",
                "joins": {selected: []},
                "keywords": ["退货状态", "是否退货"],
            }
        )

    dim_ids = [d["id"] for d in dimensions]
    if not dim_ids:
        return [], []

    measures: list[dict[str, Any]] = []
    if "total_amount" in cols:
        measures.append(
            {
                "id": "gmv",
                "name": "GMV",
                "description": f"销售总金额（SUM({selected}.total_amount)）。",
                "unit": "金额",
                "agg": "ROUND(SUM(total_amount), 2)",
                "fact": selected,
                "from": q_table,
                "valid_filter": False,
                "allowed_dimensions": list(dim_ids),
                "keywords": ["GMV", "销售额", "成交额", "销售总额"],
            }
        )
    if "order_id" in cols:
        measures.append(
            {
                "id": "order_count",
                "name": "订单数",
                "description": f"去重订单数（COUNT(DISTINCT {selected}.order_id)）。",
                "unit": "笔",
                "agg": "COUNT(DISTINCT order_id)",
                "fact": selected,
                "from": q_table,
                "valid_filter": False,
                "allowed_dimensions": list(dim_ids),
                "keywords": ["订单数", "订单量", "多少笔订单"],
            }
        )
    if "quantity" in cols:
        measures.append(
            {
                "id": "units_sold",
                "name": "销量",
                "description": f"销售总件数（SUM({selected}.quantity)）。",
                "unit": "件",
                "agg": "ROUND(SUM(quantity), 0)",
                "fact": selected,
                "from": q_table,
                "valid_filter": False,
                "allowed_dimensions": list(dim_ids),
                "keywords": ["销量", "销售件数", "总件数", "卖了多少件"],
            }
        )
    if "customer_id" in cols:
        measures.append(
            {
                "id": "customer_count",
                "name": "客户数",
                "description": f"去重客户数（COUNT(DISTINCT {selected}.customer_id)）。",
                "unit": "人",
                "agg": "COUNT(DISTINCT customer_id)",
                "fact": selected,
                "from": q_table,
                "valid_filter": False,
                "allowed_dimensions": list(dim_ids),
                "keywords": ["客户数", "多少客户", "买家数"],
            }
        )
    if "product_id" in cols:
        prod_dims = [d for d in dim_ids if d != "product"]
        if prod_dims:
            measures.append(
                {
                    "id": "product_count",
                    "name": "商品数",
                    "description": f"去重商品数（COUNT(DISTINCT {selected}.product_id)）。",
                    "unit": "种",
                    "agg": "COUNT(DISTINCT product_id)",
                    "fact": selected,
                    "from": q_table,
                    "valid_filter": False,
                    "allowed_dimensions": prod_dims,
                    "keywords": ["商品数", "多少种商品"],
                }
            )
    if "returned" in cols:
        ret_dims = [d for d in dim_ids if d != "returned"]
        if ret_dims:
            measures.append(
                {
                    "id": "return_count",
                    "name": "退货记录数",
                    "description": f"退货记录总数（SUM({selected}.returned)）。",
                    "unit": "条",
                    "agg": "SUM(returned)",
                    "fact": selected,
                    "from": q_table,
                    "valid_filter": False,
                    "allowed_dimensions": ret_dims,
                    "keywords": ["退货数", "退货记录数", "退货量"],
                }
            )

    if not measures:
        return [], []
    return measures, dimensions


def run_semantic_query(
    question: str,
    model_callable: Callable[[str], str],
    db_path: str | Path,
    *,
    measures: Sequence[Mapping[str, Any]] | None = None,
    dimensions: Sequence[Mapping[str, Any]] | None = None,
    max_rows: int = 100,
    timeout_seconds: float = 2.0,
    schema_pack: str = "builtin",
    has_entity_filter: bool = False,
) -> dict[str, Any]:
    """Decompose → allowlist-check → assemble SQL → execute read-only.

    Returns {"status": "unsupported"} instead of raising when the model output
    cannot be decomposed or fails the allowlist, so callers can fall back to
    Text-to-SQL (consistent with run_metric_question_with_router).
    """
    if measures is None:
        measures = load_measures()
    if dimensions is None:
        dimensions = load_dimensions()

    reason = _exceeds_semantic_layer(question, has_entity_filter=has_entity_filter)
    if reason is not None:
        return {"status": "unsupported", "sql": None, "reason": reason}

    try:
        intent = parse_semantic_output(
            model_callable(build_decompose_prompt(question, measures, dimensions))
        )
        validated = validate_semantic_intent(intent, measures, dimensions)
    except SemanticLayerError as exc:
        return {
            "status": "unsupported",
            "sql": None,
            "reason": str(exc),
        }

    sql = build_sql(validated, schema_pack=schema_pack)
    result = run_approved_sql(
        db_path,
        sql,
        max_rows=max_rows,
        timeout_seconds=timeout_seconds,
    )
    return {
        "status": "ok",
        **result,
        "sql": sql,
        "measure_id": validated["measure"]["id"],
        "dimension_id": validated["dimension"]["id"] if validated["dimension"] else None,
        "aggregation": validated["aggregation"],
        "source": "semantic_layer",
    }


def _find_by_id(
    items: Sequence[Mapping[str, Any]],
    item_id: str | None,
) -> Mapping[str, Any] | None:
    if item_id is None:
        return None
    for item in items:
        if str(item.get("id")) == str(item_id):
            return item
    return None


# ═══════════════════════════════════════════════════════════
# Phase 2 (M2.2)：白名单受控 Query Plan DSL v2（多维 / 参数化筛选 / top-N / 同环比）
# ═══════════════════════════════════════════════════════════

VALID_FILTER_OPS = ("eq", "ne", "in", "between", "gt", "gte", "lt", "lte")
VALID_TIME_GRAINS = ("day", "week", "month", "quarter", "year")
VALID_COMPARISONS = ("mom", "yoy")


def validate_query_plan(
    plan: Mapping[str, Any],
    measures: Sequence[Mapping[str, Any]],
    dimensions: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """白名单校验 Query Plan DSL v2，严禁任意 SQL 片段或未授权字段进入查询编译。"""
    if not isinstance(plan, Mapping):
        raise SemanticLayerError("Query Plan 必须是 JSON 对象")

    raw_measures = plan.get("measures")
    if not isinstance(raw_measures, list) or not raw_measures:
        raise SemanticLayerError("Query Plan 缺少非空 measures 列表")

    resolved_measures: list[Mapping[str, Any]] = []
    allowed_dims_intersection: set[str] | None = None
    for mid in raw_measures:
        m = _find_by_id(measures, mid)
        if m is None:
            raise SemanticLayerError(f"未知度量: {mid}")
        if m.get("derived"):
            raise SemanticLayerError(f"派生度量 {mid} 不参与自由 DSL 组合")
        resolved_measures.append(m)
        m_dims = set(m.get("allowed_dimensions", []))
        allowed_dims_intersection = (
            m_dims if allowed_dims_intersection is None else (allowed_dims_intersection & m_dims)
        )

    raw_dims = plan.get("dimensions") or []
    if not isinstance(raw_dims, list):
        raise SemanticLayerError("dimensions 必须是列表")
    resolved_dims: list[Mapping[str, Any]] = []
    for did in raw_dims:
        d = _find_by_id(dimensions, did)
        if d is None:
            raise SemanticLayerError(f"未知维度: {did}")
        if allowed_dims_intersection is not None and did not in allowed_dims_intersection:
            raise SemanticLayerError(f"维度 {did} 不在所选度量的公共 allowed_dimensions 内")
        resolved_dims.append(d)

    raw_filters = plan.get("filters") or []
    if not isinstance(raw_filters, list):
        raise SemanticLayerError("filters 必须是列表")
    resolved_filters: list[dict[str, Any]] = []
    for flt in raw_filters:
        if not isinstance(flt, Mapping):
            raise SemanticLayerError("单个 filter 必须是对象")
        dim_id = flt.get("dim")
        op = str(flt.get("op") or "").lower()
        if op not in VALID_FILTER_OPS:
            raise SemanticLayerError(f"非法筛选操作符: {op}")
        d = _find_by_id(dimensions, dim_id)
        if d is None:
            raise SemanticLayerError(f"筛选字段不在维度白名单内: {dim_id}")
        if allowed_dims_intersection is not None and dim_id not in allowed_dims_intersection:
            raise SemanticLayerError(f"筛选维度 {dim_id} 不允许用于当前度量")
        values = flt.get("values")
        if op == "in":
            if not isinstance(values, list) or not values:
                raise SemanticLayerError("in 筛选必须提供非空 values 列表")
        elif op == "between":
            if not isinstance(values, list) or len(values) != 2:
                raise SemanticLayerError("between 筛选必须提供恰好 2 个值")
        else:
            if isinstance(values, list):
                if len(values) != 1:
                    raise SemanticLayerError(f"{op} 筛选必须提供单个值")
                values = values[0]
            if values is None:
                raise SemanticLayerError(f"{op} 筛选值不能为空")
        resolved_filters.append({"dimension": d, "op": op, "values": values})

    time_grain = plan.get("time_grain")
    if time_grain is not None and time_grain not in VALID_TIME_GRAINS:
        raise SemanticLayerError(f"非法 time_grain: {time_grain}")

    comparison = plan.get("comparison")
    if comparison is not None and comparison not in VALID_COMPARISONS:
        raise SemanticLayerError(f"非法 comparison: {comparison}")

    limit = plan.get("limit")
    if limit is not None:
        if not isinstance(limit, int) or isinstance(limit, bool) or not (1 <= limit <= 100):
            raise SemanticLayerError("limit 必须是 1 到 100 之间的整数")

    order_by = plan.get("order_by")
    resolved_order: dict[str, str] | None = None
    if order_by is not None:
        if not isinstance(order_by, Mapping):
            raise SemanticLayerError("order_by 必须是对象")
        field = str(order_by.get("field") or "")
        direction = str(order_by.get("dir") or "desc").lower()
        if direction not in {"asc", "desc"}:
            raise SemanticLayerError(f"非法排序方向: {direction}")
        valid_fields = {str(m["id"]) for m in resolved_measures} | {str(d["label"]) for d in resolved_dims} | {str(d["id"]) for d in resolved_dims}
        if field not in valid_fields:
            raise SemanticLayerError(f"非法排序字段: {field}")
        resolved_order = {"field": field, "dir": direction}

    return {
        "measures": resolved_measures,
        "dimensions": resolved_dims,
        "filters": resolved_filters,
        "time_grain": time_grain,
        "comparison": comparison,
        "order_by": resolved_order,
        "limit": limit,
    }


def compile_query_plan_sql(
    validated_plan: Mapping[str, Any],
    *,
    schema_pack: str = "builtin",
) -> tuple[str, list[Any]]:
    """将白名单校验后的 Query Plan DSL 编译为参数化只读 SQL 与绑定参数列表。"""
    measures = validated_plan["measures"]
    dims = validated_plan["dimensions"]
    filters = validated_plan["filters"]
    comparison = validated_plan["comparison"]
    order_by = validated_plan["order_by"]
    limit = validated_plan["limit"]

    # 收集所有需要的 join（按事实表去重，保持顺序）
    primary_fact = measures[0]["fact"]
    primary_from = measures[0]["from"]
    seen_joins: list[str] = []

    def _add_joins(dim_obj: Mapping[str, Any]) -> None:
        for j in dim_obj.get("joins", {}).get(primary_fact, []):
            if j not in seen_joins:
                seen_joins.append(j)

    for d in dims:
        _add_joins(d)
    for flt in filters:
        _add_joins(flt["dimension"])

    select_parts: list[str] = []
    group_parts: list[str] = []
    for d in dims:
        select_parts.append(f"{d['select_col']} AS {d['label']}")
        group_parts.append(str(d["group_by"]))

    for m in measures:
        select_parts.append(f"{m['agg']} AS {m['id']}")

    where_parts: list[str] = []
    params: list[Any] = []
    for m in measures:
        vf = _resolve_valid_filter_sql(m, schema_pack=schema_pack)
        if vf and vf not in where_parts:
            where_parts.append(vf)

    op_map = {"eq": "=", "ne": "!=", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
    for flt in filters:
        col = flt["dimension"]["select_col"]
        op = flt["op"]
        vals = flt["values"]
        if op == "in":
            placeholders = ", ".join("?" for _ in vals)
            where_parts.append(f"{col} IN ({placeholders})")
            params.extend(vals)
        elif op == "between":
            where_parts.append(f"{col} BETWEEN ? AND ?")
            params.extend(vals)
        else:
            where_parts.append(f"{col} {op_map[op]} ?")
            params.append(vals)

    join_sql = (" " + " ".join(seen_joins)) if seen_joins else ""
    where_sql = (" WHERE " + " AND ".join(where_parts)) if where_parts else ""
    group_sql = (" GROUP BY " + ", ".join(group_parts)) if group_parts else ""

    base_sql = f"SELECT {', '.join(select_parts)} FROM {primary_from}{join_sql}{where_sql}{group_sql}"

    if comparison in {"mom", "yoy"} and dims:
        first_measure_id = measures[0]["id"]
        first_dim_label = dims[0]["label"]
        lag_n = 1 if comparison == "mom" else 12
        sql = (
            f"WITH base AS ({base_sql}) "
            f"SELECT base.*, "
            f"LAG({first_measure_id}, {lag_n}) OVER (ORDER BY {first_dim_label}) AS prev_{first_measure_id}, "
            f"ROUND(100.0 * ({first_measure_id} - LAG({first_measure_id}, {lag_n}) OVER (ORDER BY {first_dim_label})) "
            f"/ NULLIF(LAG({first_measure_id}, {lag_n}) OVER (ORDER BY {first_dim_label}), 0), 2) AS {comparison}_pct "
            f"FROM base"
        )
    else:
        sql = base_sql

    if order_by:
        sql += f" ORDER BY {order_by['field']} {order_by['dir'].upper()}"
    elif dims:
        sql += f" ORDER BY {dims[0]['order_col']}"

    if limit is not None:
        sql += f" LIMIT {int(limit)}"

    return f"{sql};", params

"""Lightweight dataset-scoped Entity Value Linking (2A).

Indexes low/medium-cardinality text dimension values from the active read-only
SQLite database (cached per ``(db_path, mtime_ns, schema_pack)`` in a bounded
LRU cache) and maps colloquial user mentions to exact canonical DB values.

All emitted canonical values are strictly intersected with values actually
present in the active database — zero hallucinated enum values.
"""
from __future__ import annotations

import difflib
import re
import sqlite3
import threading
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_CACHE_LOCK = threading.Lock()
_ENTITY_INDEX_CACHE: OrderedDict[tuple[str, int, str], dict[tuple[str, str], list[str]]] = OrderedDict()
_MAX_INDEX_CACHE = 32

# Pre-configured dimension targets per known schema_pack
_KNOWN_TARGETS: dict[str, tuple[tuple[str, str], ...]] = {
    "builtin": (
        ("products", "category"),
        ("customers", "city"),
        ("orders", "channel"),
        ("customers", "channel"),
        ("orders", "status"),
        ("returns", "reason"),
        ("products", "product_name"),
    ),
    "olist": (
        ("product_category_name_translation", "product_category_name_english"),
        ("olist_products_dataset", "product_category_name"),
        ("olist_customers_dataset", "customer_state"),
        ("olist_customers_dataset", "customer_city"),
        ("olist_sellers_dataset", "seller_state"),
        ("olist_orders_dataset", "order_status"),
        ("olist_order_payments_dataset", "payment_type"),
    ),
}

_PRIORITY_HIGH_CARD_COLS = frozenset(
    {
        "city",
        "customer_city",
        "product_name",
        "category",
        "region",
        "product_category_name_english",
    }
)

_SKIP_COL_EXACT = frozenset({"id", "uuid", "guid", "url", "email", "phone", "mobile", "address"})
_SKIP_COL_SUFFIXES = (
    "_id",
    "_date",
    "_time",
    "_timestamp",
    "_at",
    "_url",
    "_email",
    "_phone",
    "_zip",
    "_prefix",
    "_comment",
    "_message",
    "_title",
    "_desc",
    "_description",
    "_hash",
)
_NUMERIC_TYPE_TOKENS = ("INT", "REAL", "FLOAT", "DOUBLE", "NUM", "DEC", "BOOL")

# Bilingual / colloquial aliases -> candidate canonical values (strictly intersected with active DB)
_COLLOQUIAL_ALIASES: dict[str, tuple[str, ...]] = {
    # Builtin cities
    "广州": ("Guangzhou", "广州"),
    "深圳": ("Shenzhen", "深圳"),
    "上海": ("Shanghai", "上海"),
    "杭州": ("Hangzhou", "杭州"),
    "佛山": ("Foshan", "佛山"),
    "珠海": ("Zhuhai", "珠海"),
    "中山": ("Zhongshan", "中山"),
    # Builtin categories
    "美妆": ("Beauty", "health_beauty", "美妆"),
    "护肤": ("Beauty", "health_beauty", "护肤"),
    "数码": ("Electronics", "computers_accessories", "electronics", "数码"),
    "电子": ("Electronics", "electronics", "computers_accessories", "电子"),
    "家居": ("Home", "home_appliances", "housewares", "furniture_decor", "家居"),
    "家具": ("Home", "furniture_decor", "家具"),
    "户外": ("Outdoor", "sports_leisure", "户外"),
    "宠物": ("Pet", "pet_shop", "宠物"),
    "运动": ("Sports", "sports_leisure", "运动"),
    # Builtin channels
    "广告": ("ads", "广告"),
    "自然流量": ("organic", "自然流量"),
    "自然渠道": ("organic", "自然流量"),
    "推荐渠道": ("referral", "推荐"),
    "推荐": ("referral", "推荐"),
    "社交渠道": ("social", "社交"),
    "社交": ("social", "社交"),
    # Statuses
    "已完成": ("completed", "delivered"),
    "已支付": ("paid",),
    "已取消": ("cancelled", "canceled"),
    "已退款": ("refunded",),
    "已送达": ("delivered",),
    "已发货": ("shipped",),
    "处理中": ("processing",),
    # Olist payment types
    "信用卡": ("credit_card",),
    "银行票据": ("boleto",),
    "票据支付": ("boleto",),
    "代金券": ("voucher",),
    "优惠券支付": ("voucher",),
    "借记卡": ("debit_card",),
    # Olist states & cities
    "圣保罗州": ("SP",),
    "圣保罗": ("sao paulo", "SP"),
    "里约热内卢州": ("RJ",),
    "里约热内卢": ("rio de janeiro", "RJ"),
    "里约州": ("RJ",),
    "里约": ("rio de janeiro", "RJ"),
    "米纳斯吉拉斯州": ("MG",),
    "米纳斯州": ("MG",),
    "米纳斯": ("MG",),
    "巴伊亚州": ("BA",),
    "巴伊亚": ("BA",),
    "巴拉那州": ("PR",),
    "巴拉那": ("PR",),
    "南里奥格兰德州": ("RS",),
    "南里奥格兰德": ("RS",),
    # Olist categories
    "健康美妆": ("health_beauty", "beleza_saude"),
    "电脑配件": ("computers_accessories", "informatica_acessorios"),
    "床品卫浴": ("bed_bath_table", "cama_mesa_banho"),
    "运动休闲": ("sports_leisure", "esporte_lazer"),
    "手表礼品": ("watches_gifts", "relogios_presentes"),
    "家具装饰": ("furniture_decor", "moveis_decoracao"),
    "家居用品": ("housewares", "utilidades_domesticas"),
    "汽车用品": ("auto", "automotivo"),
    "玩具": ("toys", "brinquedos"),
    "母婴": ("baby", "bebes"),
}

_STATUS_LIKE_COLS = frozenset({"status", "order_status", "returned"})
_METRIC_OR_GROUP_STATUS_RE = re.compile(
    r"有效订单|已送达订单|退货率|退款率|退货比例|退款比例|各状态|按状态|状态分布|每个状态|所有状态|全部状态"
)
_ASCII_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{3,}")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_NON_ALNUM_SEP_RE = re.compile(r"[\s_\-]+")
_STOP_ASCII_TOKENS = frozenset(
    {
        "select",
        "from",
        "where",
        "group",
        "order",
        "limit",
        "total",
        "count",
        "sales",
        "amount",
        "orders",
        "order",
        "customer",
        "customers",
        "product",
        "products",
        "category",
        "region",
        "city",
        "state",
        "channel",
        "status",
        "month",
        "year",
        "olist",
        "data",
        "rate",
        "average",
        "price",
        "payment",
        "review",
        "score",
        "delivered",
        "completed",
        "table",
        "metric",
        "report",
    }
)


@dataclass(frozen=True)
class EntityLinkMatch:
    """One verified mapping from a user-question mention to a DB canonical value."""

    mention: str
    table: str
    column: str
    canonical_value: str
    match_type: str  # "alias" | "exact" | "fuzzy"
    score: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "mention": self.mention,
            "table": self.table,
            "column": self.column,
            "canonical_value": self.canonical_value,
            "match_type": self.match_type,
            "score": round(float(self.score), 3),
        }


def clear_entity_index_cache() -> None:
    """Clear the in-memory entity value index cache (useful in tests)."""
    with _CACHE_LOCK:
        _ENTITY_INDEX_CACHE.clear()


def _quote_ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _normalize_key(text: str) -> str:
    return _NON_ALNUM_SEP_RE.sub(" ", str(text or "").strip().lower()).strip()


def _is_candidate_text_column(col_name: str, col_type: str) -> bool:
    low_name = str(col_name or "").strip().lower()
    if not low_name or low_name in _SKIP_COL_EXACT:
        return False
    if any(low_name.endswith(suffix) for suffix in _SKIP_COL_SUFFIXES):
        return False
    upper_type = str(col_type or "").upper()
    if upper_type and any(tok in upper_type for tok in _NUMERIC_TYPE_TOKENS):
        return False
    return True


def _sample_column_values(
    conn: sqlite3.Connection,
    table: str,
    column: str,
    *,
    max_distinct: int,
    top_k_high_card: int,
) -> list[str]:
    q_table = _quote_ident(table)
    q_col = _quote_ident(column)
    rows = conn.execute(
        f"SELECT DISTINCT {q_col} FROM {q_table} "
        f"WHERE {q_col} IS NOT NULL AND TRIM(CAST({q_col} AS TEXT)) != '' "
        f"LIMIT ?",
        (max_distinct + 1,),
    ).fetchall()
    if len(rows) <= max_distinct:
        values = [str(r[0]).strip() for r in rows if str(r[0]).strip()]
    elif column.lower() in _PRIORITY_HIGH_CARD_COLS:
        top_rows = conn.execute(
            f"SELECT {q_col}, COUNT(*) AS cnt FROM {q_table} "
            f"WHERE {q_col} IS NOT NULL AND TRIM(CAST({q_col} AS TEXT)) != '' "
            f"GROUP BY {q_col} ORDER BY cnt DESC LIMIT ?",
            (top_k_high_card,),
        ).fetchall()
        values = [str(r[0]).strip() for r in top_rows if str(r[0]).strip()]
    else:
        return []
    # Skip overly verbose free-text columns
    if any(len(v) > 64 for v in values[:20]):
        return []
    return values


def build_entity_index(
    db_path: str | Path,
    schema_pack: str = "builtin",
    *,
    max_distinct: int = 200,
    top_k_high_card: int = 100,
) -> dict[tuple[str, str], list[str]]:
    """Build or retrieve a cached read-only index of ``(table, column) -> [values]``."""
    try:
        path = Path(db_path).expanduser().resolve()
        if not path.is_file():
            return {}
        mtime_ns = path.stat().st_mtime_ns
    except OSError:
        return {}

    pack = (schema_pack or "builtin").strip().lower()
    cache_key = (str(path), mtime_ns, pack)
    with _CACHE_LOCK:
        cached = _ENTITY_INDEX_CACHE.get(cache_key)
        if cached is not None:
            _ENTITY_INDEX_CACHE.move_to_end(cache_key)
            return cached

    index: dict[tuple[str, str], list[str]] = {}
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=2.0)
        conn.execute("PRAGMA query_only = ON")
        conn.execute("PRAGMA temp_store = MEMORY")
        tables = [
            str(r[0])
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        table_set = set(tables)

        targets: list[tuple[str, str]] = []
        known = _KNOWN_TARGETS.get(pack)
        if known:
            for tbl, col in known:
                if tbl in table_set:
                    cols = {
                        str(r[1])
                        for r in conn.execute(f"PRAGMA table_info({_quote_ident(tbl)})").fetchall()
                    }
                    if col in cols:
                        targets.append((tbl, col))

        # Auto-discover for custom wide tables or fallback if known targets matched nothing
        if not targets or pack == "custom":
            seen = set(targets)
            for tbl in tables:
                info = conn.execute(f"PRAGMA table_info({_quote_ident(tbl)})").fetchall()
                for _cid, col_name, col_type, *_rest in info:
                    if (tbl, col_name) in seen:
                        continue
                    if _is_candidate_text_column(col_name, col_type):
                        targets.append((tbl, str(col_name)))
                        seen.add((tbl, str(col_name)))

        for tbl, col in targets:
            try:
                vals = _sample_column_values(
                    conn,
                    tbl,
                    col,
                    max_distinct=max_distinct,
                    top_k_high_card=top_k_high_card,
                )
                if vals:
                    index[(tbl, col)] = vals
            except sqlite3.Error:
                continue
    except sqlite3.Error:
        return {}
    finally:
        if conn is not None:
            conn.close()

    with _CACHE_LOCK:
        _ENTITY_INDEX_CACHE[cache_key] = index
        _ENTITY_INDEX_CACHE.move_to_end(cache_key)
        while len(_ENTITY_INDEX_CACHE) > _MAX_INDEX_CACHE:
            _ENTITY_INDEX_CACHE.popitem(last=False)
    return index


def _alias_in_question(alias: str, question: str, q_low: str) -> bool:
    if _CJK_RE.search(alias):
        return alias in question
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(alias.lower())}(?![a-z0-9])", q_low))


def _is_two_letter_ascii(val: str) -> bool:
    return len(val) == 2 and val.isascii() and val.isalpha()


def _exact_value_in_question(canonical: str, question: str, q_norm: str) -> bool:
    """Match a canonical DB value inside the question with short-code guards."""
    if not canonical or len(canonical) < 2:
        return False

    if _CJK_RE.search(canonical):
        return canonical in question

    # 2-letter ASCII codes (e.g., Brazilian state codes SP / RJ / MG)
    if _is_two_letter_ascii(canonical):
        code_upper = canonical.upper()
        # Require standalone uppercase token or adjacent "州"/"state"
        if re.search(rf"(?<![A-Za-z0-9]){re.escape(code_upper)}(?![A-Za-z0-9])", question):
            return True
        if re.search(
            rf"(?<![A-Za-z0-9]){re.escape(canonical)}(?:\s*(?:州|state))(?![A-Za-z0-9])",
            question,
            flags=re.IGNORECASE,
        ):
            return True
        if re.search(
            rf"state\s+{re.escape(canonical)}(?![A-Za-z0-9])",
            question,
            flags=re.IGNORECASE,
        ):
            return True
        return False

    norm_val = _normalize_key(canonical)
    if len(norm_val) < 2:
        return False
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(norm_val)}(?![a-z0-9])", q_norm))


def _fuzzy_match_score(token: str, canonical: str) -> float:
    return difflib.SequenceMatcher(None, _normalize_key(token), _normalize_key(canonical)).ratio()


def link_question_entities(
    question: str,
    db_path: str | Path | None,
    *,
    schema_pack: str = "builtin",
    max_matches: int = 8,
) -> list[EntityLinkMatch]:
    """Map colloquial mentions in ``question`` to verified values in ``db_path``."""
    text = (question or "").strip()
    if not text or not db_path:
        return []

    index = build_entity_index(db_path, schema_pack=schema_pack)
    if not index:
        return []

    # Reverse lookup: normalized value -> list[(table, column, canonical_value)]
    norm_lookup: dict[str, list[tuple[str, str, str]]] = {}
    for (tbl, col), vals in index.items():
        for val in vals:
            nkey = _normalize_key(val)
            if not nkey:
                continue
            norm_lookup.setdefault(nkey, []).append((tbl, col, val))

    best: dict[tuple[str, str, str], EntityLinkMatch] = {}

    def _record(match: EntityLinkMatch) -> None:
        key = (match.table, match.column, match.canonical_value)
        prev = best.get(key)
        if prev is None or match.score > prev.score:
            best[key] = match

    q_low = text.lower()
    q_norm = _normalize_key(text)

    # Tier 1: Colloquial/bilingual alias dictionary intersected strictly with DB values
    matched_alias_spans: list[str] = []
    for alias in sorted(_COLLOQUIAL_ALIASES.keys(), key=len, reverse=True):
        if not _alias_in_question(alias, text, q_low):
            continue
        # Avoid shorter alias overshadowing an already matched longer alias (e.g. 圣保罗 inside 圣保罗州)
        if any(alias in longer and alias != longer for longer in matched_alias_spans):
            continue
        found_any = False
        for candidate in _COLLOQUIAL_ALIASES[alias]:
            targets = norm_lookup.get(_normalize_key(candidate))
            if not targets:
                continue
            found_any = True
            for tbl, col, canonical in targets:
                _record(
                    EntityLinkMatch(
                        mention=alias,
                        table=tbl,
                        column=col,
                        canonical_value=canonical,
                        match_type="alias",
                        score=0.98,
                    )
                )
        if found_any:
            matched_alias_spans.append(alias)

    # Tier 2: Case/separator-normalized exact match against indexed DB values
    for (tbl, col), vals in index.items():
        for canonical in vals:
            if _exact_value_in_question(canonical, text, q_norm):
                _record(
                    EntityLinkMatch(
                        mention=canonical,
                        table=tbl,
                        column=col,
                        canonical_value=canonical,
                        match_type="exact",
                        score=1.0,
                    )
                )

    # Tier 3: Conservative fuzzy fallback for ASCII tokens length >= 4
    ascii_tokens = [
        tok for tok in _ASCII_TOKEN_RE.findall(text) if tok.lower() not in _STOP_ASCII_TOKENS
    ]
    for tok in ascii_tokens:
        tok_norm = _normalize_key(tok)
        if tok_norm in norm_lookup:
            continue
        best_fuzzy: tuple[float, str, str, str] | None = None
        for (tbl, col), vals in index.items():
            for canonical in vals:
                if _CJK_RE.search(canonical) or len(canonical) < 4:
                    continue
                ratio = _fuzzy_match_score(tok, canonical)
                if ratio >= 0.82 and (best_fuzzy is None or ratio > best_fuzzy[0]):
                    best_fuzzy = (ratio, tbl, col, canonical)
        if best_fuzzy is not None:
            ratio, tbl, col, canonical = best_fuzzy
            _record(
                EntityLinkMatch(
                    mention=tok,
                    table=tbl,
                    column=col,
                    canonical_value=canonical,
                    match_type="fuzzy",
                    score=ratio,
                )
            )

    ranked = sorted(best.values(), key=lambda m: (-m.score, m.table, m.column, m.canonical_value))
    return ranked[:max_matches]


def has_filter_entity_match(matches: Sequence[EntityLinkMatch], question: str) -> bool:
    """Return True if matches contain a high-confidence value filter (excluding metric/group status words)."""
    if not matches:
        return False
    text = question or ""
    ignore_status = bool(_METRIC_OR_GROUP_STATUS_RE.search(text))
    for match in matches:
        if match.score < 0.85:
            continue
        if ignore_status and match.column.lower() in _STATUS_LIKE_COLS:
            continue
        return True
    return False


def format_entity_hints_block(matches: Sequence[EntityLinkMatch]) -> str:
    """Format verified entity links as a concise prompt section for Text-to-SQL."""
    if not matches:
        return ""
    lines = ["## 实体值链接提示（已核验的库内真实枚举值）"]
    lines.append("请在 WHERE 条件中严格使用以下库内真实取值（不要自行翻译或改写大小写）：")
    for m in matches:
        lines.append(
            f"- 用户提及「{m.mention}」→ `{m.table}.{m.column} = '{m.canonical_value}'`"
        )
    return "\n".join(lines)

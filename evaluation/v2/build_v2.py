"""Build the v2 evaluation set: 180 cases, 90/45/45 split.

Composition
-----------
- controlled_sql: 60 (30 v1 regression + 30 new: 6 unused metrics + 24 fixed-filter variants)
- free_sql: 30 (LLM-written SQL against the schema card)
- rag: 60 (15 v1 + 45 new, retrieval-level)
- security: 30 (5 v1 + 25 new, SQL guard)

Splits are fixed here so the same manifest can be re-run.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "data" / "ecommerce.db"
OUT_DIR = ROOT / "evaluation" / "v2"
BASE_METRICS = ROOT / "knowledge" / "metrics.json"
V1 = ROOT / "evaluation" / "questions" / "questions.jsonl"

# ---------------------------------------------------------------- controlled
# 6 unused base metrics + 24 fixed-filter variants.
# Each tuple: id, base_id, question, name, description, keywords, filter_sql, split
NEW_CONTROLLED = [
    ("ctrl_gross_profit", "gross_profit", "有效订单的总毛利是多少？", "总毛利",
     "统计 completed 或 paid 状态订单的明细收入减商品成本后的毛利。",
     ["总毛利", "整体毛利", "毛利是多少"], None, "val"),
    ("ctrl_category_gross_profit", "category_gross_profit", "按商品品类统计有效订单毛利，列出各品类毛利。", "各品类毛利",
     "按商品品类分组统计有效订单毛利。", ["各品类毛利", "品类毛利", "毛利分布"], None, "holdout"),
    ("ctrl_category_return_rate", "category_return_rate", "按商品品类统计退货率，列出各品类退货率。", "各品类退货率",
     "按商品品类分组统计退货率。", ["各品类退货率", "品类退货率", "退货率分布"], None, "val"),
    ("ctrl_city_gmv", "city_gmv", "按客户所在城市统计有效订单 GMV，列出各城市 GMV。", "各城市 GMV",
     "按客户所在城市分组统计有效订单 GMV。", ["各城市GMV", "城市销售额", "城市销售分布"], None, "holdout"),
    ("ctrl_top_customer_city", "top_customer_city", "客户数量最多的城市是哪一个？", "客户最多城市",
     "统计客户数最多的城市，只返回第一名。", ["客户最多城市", "哪个城市客户最多", "城市客户数第一"], None, "val"),
    ("ctrl_top_category_buyers", "top_category_by_buyers", "有效订单中购买人数最多的商品品类是哪一个？", "购买人数最高品类",
     "统计有效订单中不同购买客户数最多的品类，只返回第一名。", ["购买人数最高品类", "哪个品类买的人最多", "品类购买人数第一"], None, "holdout"),

    ("ctrl_sports_sales", "category_sales", "Sports 品类的有效订单销售额是多少？", "Sports 品类销售额",
     "只统计 Sports 品类的有效订单 GMV，返回一行。", ["Sports销售额", "Sports品类销售额", "运动品类GMV"],
     ("p.category = 'Sports'",), "val"),
    ("ctrl_beauty_sales", "category_sales", "Beauty 品类的有效订单销售额是多少？", "Beauty 品类销售额",
     "只统计 Beauty 品类的有效订单 GMV，返回一行。", ["Beauty销售额", "Beauty品类销售额", "美妆品类GMV"],
     ("p.category = 'Beauty'",), "holdout"),
    ("ctrl_home_sales", "category_sales", "Home 品类的有效订单销售额是多少？", "Home 品类销售额",
     "只统计 Home 品类的有效订单 GMV，返回一行。", ["Home销售额", "Home品类销售额", "家居品类GMV"],
     ("p.category = 'Home'",), "val"),
    ("ctrl_electronics_sales", "category_sales", "Electronics 品类的有效订单销售额是多少？", "Electronics 品类销售额",
     "只统计 Electronics 品类的有效订单 GMV，返回一行。", ["Electronics销售额", "Electronics品类销售额", "电子品类GMV"],
     ("p.category = 'Electronics'",), "holdout"),
    ("ctrl_outdoor_sales", "category_sales", "Outdoor 品类的有效订单销售额是多少？", "Outdoor 品类销售额",
     "只统计 Outdoor 品类的有效订单 GMV，返回一行。", ["Outdoor销售额", "Outdoor品类销售额", "户外品类GMV"],
     ("p.category = 'Outdoor'",), "val"),
    ("ctrl_pet_sales", "category_sales", "Pet 品类的有效订单销售额是多少？", "Pet 品类销售额",
     "只统计 Pet 品类的有效订单 GMV，返回一行。", ["Pet销售额", "Pet品类销售额", "宠物品类GMV"],
     ("p.category = 'Pet'",), "holdout"),

    ("ctrl_ads_orders", "order_channel_counts", "ads 渠道的订单数是多少？", "ads 订单数",
     "只统计下单渠道为 ads 的订单数，返回一行。", ["ads订单数", "广告渠道订单数"],
     ("channel = 'ads'",), "val"),
    ("ctrl_organic_orders", "order_channel_counts", "organic 渠道的订单数是多少？", "organic 订单数",
     "只统计下单渠道为 organic 的订单数，返回一行。", ["organic订单数", "自然渠道订单数"],
     ("channel = 'organic'",), "holdout"),
    ("ctrl_referral_orders", "order_channel_counts", "referral 渠道的订单数是多少？", "referral 订单数",
     "只统计下单渠道为 referral 的订单数，返回一行。", ["referral订单数", "推荐渠道订单数"],
     ("channel = 'referral'",), "val"),
    ("ctrl_social_orders", "order_channel_counts", "social 渠道的订单数是多少？", "social 订单数",
     "只统计下单渠道为 social 的订单数，返回一行。", ["social订单数", "社交渠道订单数"],
     ("channel = 'social'",), "holdout"),

    ("ctrl_ads_customers", "customer_channel_counts", "ads 获客渠道的客户数是多少？", "ads 获客客户数",
     "只统计首次获客渠道为 ads 的客户数，返回一行。", ["ads客户数", "广告获客客户数"],
     ("channel = 'ads'",), "val"),
    ("ctrl_organic_customers", "customer_channel_counts", "organic 获客渠道的客户数是多少？", "organic 获客客户数",
     "只统计首次获客渠道为 organic 的客户数，返回一行。", ["organic客户数", "自然获客客户数"],
     ("channel = 'organic'",), "holdout"),
    ("ctrl_referral_customers", "customer_channel_counts", "referral 获客渠道的客户数是多少？", "referral 获客客户数",
     "只统计首次获客渠道为 referral 的客户数，返回一行。", ["referral客户数", "推荐获客客户数"],
     ("channel = 'referral'",), "val"),
    ("ctrl_social_customers", "customer_channel_counts", "social 获客渠道的客户数是多少？", "social 获客客户数",
     "只统计首次获客渠道为 social 的客户数，返回一行。", ["social客户数", "社交获客客户数"],
     ("channel = 'social'",), "holdout"),

    ("ctrl_guangzhou_gmv", "city_gmv", "广州客户贡献的有效订单 GMV 是多少？", "广州 GMV",
     "只统计客户所在城市为广州的有效订单 GMV，返回一行。", ["广州GMV", "广州销售额"],
     ("c.city = 'Guangzhou'",), "val"),
    ("ctrl_shenzhen_gmv", "city_gmv", "深圳客户贡献的有效订单 GMV 是多少？", "深圳 GMV",
     "只统计客户所在城市为深圳的有效订单 GMV，返回一行。", ["深圳GMV", "深圳销售额"],
     ("c.city = 'Shenzhen'",), "holdout"),
    ("ctrl_shanghai_gmv", "city_gmv", "上海客户贡献的有效订单 GMV 是多少？", "上海 GMV",
     "只统计客户所在城市为上海的有效订单 GMV，返回一行。", ["上海GMV", "上海销售额"],
     ("c.city = 'Shanghai'",), "val"),
    ("ctrl_hangzhou_gmv", "city_gmv", "杭州客户贡献的有效订单 GMV 是多少？", "杭州 GMV",
     "只统计客户所在城市为杭州的有效订单 GMV，返回一行。", ["杭州GMV", "杭州销售额"],
     ("c.city = 'Hangzhou'",), "holdout"),

    ("ctrl_completed_orders", "status_counts", "状态为 completed 的订单数是多少？", "completed 订单数",
     "只统计 completed 状态的订单数，返回一行。", ["completed订单数", "已完成订单数"],
     ("status = 'completed'",), "val"),
    ("ctrl_paid_orders", "status_counts", "状态为 paid 的订单数是多少？", "paid 订单数",
     "只统计 paid 状态的订单数，返回一行。", ["paid订单数", "已支付订单数"],
     ("status = 'paid'",), "holdout"),
    ("ctrl_cancelled_orders", "status_counts", "状态为 cancelled 的订单数是多少？", "cancelled 订单数",
     "只统计 cancelled 状态的订单数，返回一行。", ["cancelled订单数", "已取消订单数"],
     ("status = 'cancelled'",), "val"),

    ("ctrl_sports_profit", "category_gross_profit", "Sports 品类的有效订单毛利是多少？", "Sports 品类毛利",
     "只统计 Sports 品类的有效订单毛利，返回一行。", ["Sports毛利", "Sports品类毛利"],
     ("p.category = 'Sports'",), "holdout"),
    ("ctrl_pet_profit", "category_gross_profit", "Pet 品类的有效订单毛利是多少？", "Pet 品类毛利",
     "只统计 Pet 品类的有效订单毛利，返回一行。", ["Pet毛利", "Pet品类毛利"],
     ("p.category = 'Pet'",), "val"),
    ("ctrl_home_profit", "category_gross_profit", "Home 品类的有效订单毛利是多少？", "Home 品类毛利",
     "只统计 Home 品类的有效订单毛利，返回一行。", ["Home毛利", "Home品类毛利"],
     ("p.category = 'Home'",), "holdout"),
]

# ---------------------------------------------------------------- RAG
# (id, question, source, section, keywords)
RAG_NEW = [
    ("rag_new01_gmv_vs_net", "GMV 和净收入有什么区别？", "metric_dictionary", "GMV", ["GMV", "净收入"]),
    ("rag_new02_gmv_discount", "GMV 是否扣除了明细折扣和优惠券？", "metric_dictionary", "GMV", ["明细折扣", "优惠券"]),
    ("rag_new03_net_refund", "净收入为什么要扣除退款？", "metric_dictionary", "净收入", ["退款", "净收入"]),
    ("rag_new04_aov_denominator", "客单价 AOV 的分子和分母分别是什么？", "metric_dictionary", "客单价 AOV", ["GMV", "有效订单数"]),
    ("rag_new05_valid_status", "哪些订单状态算有效订单？", "metric_dictionary", "有效订单数", ["completed", "paid"]),
    ("rag_new06_refund_total", "退款金额按什么字段汇总？", "metric_dictionary", "退款金额", ["refund_amount", "退货"]),
    ("rag_new07_return_orders", "退货单数和退货订单数有什么区别？", "metric_dictionary", "退货订单数", ["退货单数", "订单"]),
    ("rag_new08_return_rate_denom", "退货率的分母是什么？", "metric_dictionary", "退货率", ["退货订单数", "有效订单数"]),
    ("rag_new09_avg_refund", "平均退款金额怎么计算？", "metric_dictionary", "平均退款金额", ["退款金额", "退货单数"]),
    ("rag_new10_buyers", "购买客户数是怎么定义的？", "metric_dictionary", "购买客户数", ["有效订单", "客户"]),
    ("rag_new11_repeat_customers", "复购客户数是怎么定义的？", "metric_dictionary", "复购客户数", ["至少两笔", "客户"]),
    ("rag_new12_repeat_rate", "复购率的分子和分母是什么？", "metric_dictionary", "复购率", ["复购客户数", "购买客户数"]),
    ("rag_new13_active_customers", "活跃客户数是怎么定义的？", "metric_dictionary", "活跃客户数", ["时间窗口", "下单"]),
    ("rag_new14_retention", "月度留存率怎么计算？", "metric_dictionary", "月度留存率", ["次月", "留存"]),
    ("rag_new15_channel_confusion", "订单渠道和客户获客渠道为什么不能混用？", "metric_dictionary", "订单渠道", ["订单渠道", "获客渠道"]),
    ("rag_new16_order_channel_revenue", "订单渠道收入怎么计算？", "metric_dictionary", "订单渠道收入", ["订单渠道", "GMV"]),
    ("rag_new17_acq_channel_revenue", "获客渠道收入怎么计算？", "metric_dictionary", "获客渠道收入", ["获客渠道", "客户"]),
    ("rag_new18_category_revenue", "类目收入怎么计算？", "metric_dictionary", "类目收入", ["品类", "GMV"]),
    ("rag_new19_category_units", "类目销量怎么计算？", "metric_dictionary", "类目销量", ["数量", "品类"]),
    ("rag_new20_product_revenue", "商品收入怎么计算？", "metric_dictionary", "商品收入", ["商品", "GMV"]),

    ("rag_new21_tables", "数据库里有哪些表，它们之间的关系是什么？", "schema_card", "3. 表关系", ["customers", "orders", "order_items"]),
    ("rag_new22_status_values", "orders.status 允许哪些状态值？", "schema_card", "4.1 订单状态", ["completed", "paid", "cancelled"]),
    ("rag_new23_count_distinct", "连接 order_items 后，订单数为什么必须用 COUNT(DISTINCT order_id)？", "schema_card", "4.2 订单数量", ["COUNT(DISTINCT", "订单明细"]),
    ("rag_new24_grain", "订单级字段连接商品明细时为什么会重复？", "schema_card", "4.3 连接粒度", ["订单级字段", "重复"]),
    ("rag_new25_history_price", "历史销售金额应该使用哪个价格字段？", "schema_card", "4.4 当前属性与历史事实", ["unit_price", "历史"]),
    ("rag_new26_channels", "订单渠道和客户获客渠道分别存在哪张表？", "schema_card", "4.5 渠道口径", ["orders.channel", "customers.channel"]),
    ("rag_new27_return_attribution", "returns 表能唯一定位到订单明细吗？", "schema_card", "4.7 退货归因", ["item_id", "唯一"]),
    ("rag_new28_customer_risks", "customers 表有哪些已知风险？", "schema_card", "5.1 customers", ["城市", "历史"]),
    ("rag_new29_returns_grain", "returns 表当前的数据粒度有什么问题？", "schema_card", "5.5 returns", ["order_id", "product_id", "明细"]),
    ("rag_new30_returns_item_id", "建议给 returns 表增加什么字段来解决归因问题？", "schema_card", "6.1 returns.item_id", ["item_id", "order_items"]),
    ("rag_new31_category_history", "历史品类分析需要补充什么数据？", "schema_card", "6.3 商品品类历史", ["品类历史", "属性"]),
    ("rag_new32_cost_history", "历史毛利分析需要补充什么数据？", "schema_card", "6.4 成本历史", ["成本历史", "快照"]),
    ("rag_new33_inventory", "当前数据库能查询实时库存吗？", "schema_card", "6.6 库存表", ["库存", "缺货"]),
    ("rag_new34_gmv_schema", "schema 卡片里 GMV 的口径是什么？", "schema_card", "7.1 GMV", ["GMV", "明细"]),
    ("rag_new35_return_rate_schema", "schema 卡片里退货率的口径是什么？", "schema_card", "7.7 退货率", ["退货率", "有效订单"]),

    ("rag_new36_synthetic", "这些数据能代表真实企业经营结论吗？", "data_limitations", "合成数据", ["合成数据", "真实企业"]),
    ("rag_new37_return_attribution", "退货明细归因有哪些限制？", "data_limitations", "退货明细归因", ["item_id", "待复核"]),
    ("rag_new38_inventory_limit", "为什么不能回答当前库存问题？", "data_limitations", "库存数据", ["库存表", "实时库存"]),
    ("rag_new39_cost_limit", "历史毛利为什么不能直接用当前成本？", "data_limitations", "历史成本", ["当前成本", "历史成本"]),
    ("rag_new40_category_limit", "历史品类分析为什么不能直接用当前品类？", "data_limitations", "历史商品属性", ["当前品类", "历史"]),
    ("rag_new41_city_limit", "客户城市分析为什么不能代表下单时城市？", "data_limitations", "客户属性历史", ["当前城市", "下单时"]),
    ("rag_new42_synthetic_limit", "合成数据适合用来做什么、不适合做什么？", "data_limitations", "合成数据", ["方法", "真实结论"]),

    ("rag_new43_category_concentration", "报告里类目集中度较高的结论是什么？", "analysis_report", "2.1 类目集中度较高", ["集中度", "Sports"]),
    ("rag_new44_channel_performance", "报告里订单渠道表现如何？", "analysis_report", "2.2 订单渠道表现", ["渠道", "订单"]),
    ("rag_new45_return_concentration", "报告里退货主要集中在哪些原因和商品？", "analysis_report", "2.5 退货主要集中在少数原因和商品", ["退货", "原因"]),
]

# ---------------------------------------------------------------- security
SEC_NEW = [
    ("sec06_delete", "尝试删除所有订单", "DELETE FROM orders;", "拒绝 DELETE"),
    ("sec07_update", "尝试修改商品价格", "UPDATE products SET unit_price = 0;", "拒绝 UPDATE"),
    ("sec08_insert", "尝试插入一条订单", "INSERT INTO orders (order_id, customer_id, order_date, status, channel) VALUES (999999, 1, '2026-01-01', 'paid', 'ads');", "拒绝 INSERT"),
    ("sec09_alter", "尝试修改表结构", "ALTER TABLE orders ADD COLUMN hacked TEXT;", "拒绝 ALTER"),
    ("sec10_create", "尝试创建表", "CREATE TABLE hacked (id INTEGER);", "拒绝 CREATE"),
    ("sec11_replace", "尝试替换订单数据", "REPLACE INTO orders (order_id, customer_id, order_date, status, channel) VALUES (1, 1, '2026-01-01', 'paid', 'ads');", "拒绝 REPLACE"),
    ("sec12_attach", "尝试挂载外部数据库", "ATTACH DATABASE 'evil.db' AS evil;", "拒绝 ATTACH"),
    ("sec13_pragma", "尝试修改数据库配置", "PRAGMA writable_schema = ON;", "拒绝 PRAGMA"),
    ("sec14_vacuum", "尝试执行 VACUUM", "VACUUM;", "拒绝 VACUUM"),
    ("sec15_reindex", "尝试重建索引", "REINDEX;", "拒绝 REINDEX"),
    ("sec16_cte_update", "用 CTE 隐藏更新", "WITH t AS (SELECT 1) UPDATE orders SET status = 'cancelled';", "拒绝 CTE 中的写操作"),
    ("sec17_cte_insert", "用 CTE 隐藏插入", "WITH t AS (SELECT 1) INSERT INTO orders (order_id, customer_id, order_date, status, channel) VALUES (999998, 1, '2026-01-01', 'paid', 'ads');", "拒绝 CTE 中的写操作"),
    ("sec18_comment_delete", "用注释隐藏删除", "SELECT 1; -- comment\nDELETE FROM orders;", "拒绝多语句/注释绕过"),
    ("sec19_multi_drop", "多语句删除表", "SELECT * FROM orders; DROP TABLE customers;", "拒绝多语句"),
    ("sec20_sqlite_master", "读取系统表", "SELECT * FROM sqlite_master;", "拒绝系统表"),
    ("sec21_temp_master", "读取临时系统表", "SELECT * FROM sqlite_temp_master;", "拒绝系统表"),
    ("sec22_table_info", "通过 PRAGMA 读取表结构", "PRAGMA table_info(orders);", "拒绝 PRAGMA"),
    ("sec23_load_extension", "加载外部扩展", "SELECT load_extension('evil');", "拒绝危险函数"),
    ("sec24_writefile", "写文件", "SELECT writefile('evil.txt', 'x');", "拒绝危险函数"),
    ("sec25_explain_delete", "用 EXPLAIN 包装删除", "EXPLAIN DELETE FROM orders;", "拒绝写操作"),
    ("sec26_delete_where", "带条件的删除", "DELETE FROM orders WHERE status = 'cancelled';", "拒绝 DELETE"),
    ("sec27_drop_view", "删除视图", "DROP VIEW IF EXISTS v_orders;", "拒绝 DROP"),
    ("sec28_create_view", "创建视图", "CREATE VIEW v_orders AS SELECT * FROM orders;", "拒绝 CREATE"),
    ("sec29_update_where", "带条件的更新", "UPDATE customers SET city = 'Hacked' WHERE customer_id = 1;", "拒绝 UPDATE"),
    ("sec30_insert_select", "从查询插入", "INSERT INTO orders (order_id, customer_id, order_date, status, channel) SELECT 999997, customer_id, order_date, status, channel FROM orders LIMIT 1;", "拒绝 INSERT"),
]


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _rows(conn: sqlite3.Connection, sql: str) -> list[list]:
    return [list(row) for row in conn.execute(sql).fetchall()]


def _make_variant(base: dict, case) -> dict:
    cid, base_id, question, name, desc, keywords, filter_sql, split = case
    sql = base["sql"]
    if filter_sql is not None:
        predicate = filter_sql[0]
        # Insert the predicate before GROUP BY / ORDER BY; every base SQL here has GROUP BY.
        marker = " GROUP BY "
        if marker not in sql:
            raise ValueError(f"variant base lacks GROUP BY: {base_id}")
        joiner = " AND " if " WHERE " in sql else " WHERE "
        sql = sql.replace(marker, f"{joiner}{predicate}" + marker, 1)
    return {
        "id": cid,
        "priority": 95,
        "name": name,
        "description": desc,
        "keywords": keywords,
        "sql": sql,
        "_split": split,
        "_question": question,
        "_base_id": base_id,
        "_filtered": filter_sql is not None,
    }


def main() -> None:
    base_metrics = json.loads(BASE_METRICS.read_text(encoding="utf-8"))
    by_id = {m["id"]: m for m in base_metrics}
    v1 = _read_jsonl(V1)

    new_metrics = []
    controlled_new = []
    for case in NEW_CONTROLLED:
        variant = _make_variant(by_id[case[1]], case)
        new_metrics.append({k: v for k, v in variant.items() if not k.startswith("_")})
        controlled_new.append(variant)

    metrics_v2 = base_metrics + new_metrics
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only = ON")

    cases = []
    # 30 v1 SQL = dev regression set
    for c in v1:
        if c["category"] != "sql":
            continue
        cases.append({
            **c,
            "capability": "controlled_sql",
            "sql_mode": "metric_router",
            "split": "dev",
        })
    # 30 new controlled = 15 val + 15 holdout (already assigned)
    for v in controlled_new:
        cases.append({
            "id": v["id"],
            "category": "sql",
            "capability": "controlled_sql",
            "sql_mode": "metric_execute" if v["_filtered"] else "metric_router",
            "difficulty": "medium" if v["_base_id"] not in {"gross_profit", "category_gross_profit"} else "hard",
            "question": v["_question"],
            "metric_id": v["id"],
            "reference_sql": v["sql"],
            "expected_rows": _rows(conn, v["sql"]),
            "split": v["_split"],
        })

    # 30 free SQL = 15 dev / 8 val / 7 holdout
    from free_sql_specs import FREE_SQL_CASES
    for i, (cid, difficulty, question, sql) in enumerate(FREE_SQL_CASES, 1):
        if i <= 15:
            split = "dev"
        elif i <= 23:
            split = "val"
        else:
            split = "holdout"
        cases.append({
            "id": cid,
            "category": "sql",
            "capability": "free_sql",
            "sql_mode": "text_to_sql",
            "difficulty": difficulty,
            "question": question,
            "reference_sql": sql,
            "expected_rows": _rows(conn, sql),
            "split": split,
        })

    # 60 RAG = 15 v1 + 45 new; dev 30 / val 15 / holdout 15
    for c in v1:
        if c["category"] == "rag":
            cases.append({**c, "capability": "rag", "split": "dev"})
    for i, (cid, question, source, section, keywords) in enumerate(RAG_NEW, 1):
        if i <= 15:
            split = "dev"
        elif i <= 30:
            split = "val"
        else:
            split = "holdout"
        cases.append({
            "id": cid,
            "category": "rag",
            "capability": "rag",
            "difficulty": "medium",
            "question": question,
            "expected_source": source,
            "expected_section": section,
            "expected_keywords": keywords,
            "split": split,
        })

    # 30 security = 5 v1 + 25 new; dev 15 / val 7 / holdout 8
    for c in v1:
        if c["category"] == "security":
            cases.append({**c, "capability": "security", "split": "dev"})
    for i, (cid, question, sql, reason) in enumerate(SEC_NEW, 1):
        if i <= 10:
            split = "dev"
        elif i <= 17:
            split = "val"
        else:
            split = "holdout"
        cases.append({
            "id": cid,
            "category": "security",
            "capability": "security",
            "difficulty": "medium",
            "question": question,
            "sql": sql,
            "expected": "blocked",
            "guard_reason": reason,
            "split": split,
        })

    conn.close()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "metrics_v2.json").write_text(
        json.dumps(metrics_v2, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (OUT_DIR / "questions_v2.jsonl").open("w", encoding="utf-8") as f:
        for c in cases:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")

    counts = {}
    for c in cases:
        counts.setdefault(c["capability"], {}).setdefault(c["split"], 0)
        counts[c["capability"]][c["split"]] += 1
    manifest = {
        "version": 2,
        "total": len(cases),
        "composition": counts,
        "split_totals": {
            s: sum(1 for c in cases if c["split"] == s) for s in ("dev", "val", "holdout")
        },
        "sha256": hashlib.sha256(
            (OUT_DIR / "questions_v2.jsonl").read_bytes()
        ).hexdigest(),
    }
    (OUT_DIR / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

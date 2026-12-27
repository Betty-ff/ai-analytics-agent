"""生成统一 50 条评测集 evaluation/questions.jsonl（30 SQL + 15 RAG + 5 安全）。

ground-truth 直接从 metrics.json 的受控 SQL 执行得出，保证 expected_rows 与指标层口径一致。
用途：作为任务验收「50 条固定评测问题」的统一入口。
"""
import json
import sqlite3
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
DB = str(ROOT / "seeds" / "ecommerce.db")
OUT = ROOT / "evaluation" / "questions" / "questions.jsonl"

# ── 30 条 SQL 题：question 与 metric_id 的映射 ──────────────────────────
# difficulty: basic（单表计数/求和）/ medium（JOIN 聚合、分组）/ hard（派生指标、Top-1）
SQL_CASES = [
    # —— 基础：单表计数 / 求和 ——
    ("sql01_total_orders", "basic", "orders 表中一共有多少笔订单？请统计所有状态。", "total_order_count"),
    ("sql02_valid_orders", "basic", "状态为 completed 或 paid 的有效订单一共有多少笔？", "valid_order_count"),
    ("sql03_customers", "basic", "customers 表中一共有多少位客户？", "customer_count"),
    ("sql04_products", "basic", "products 表中一共有多少种商品？", "product_count"),
    ("sql05_returns", "basic", "returns 表中一共有多少条退货记录？", "return_count"),
    ("sql06_refund_total", "basic", "returns 表中所有退款金额合计是多少？", "refund_total"),
    ("sql07_buyers", "basic", "至少产生过一笔订单的不同客户有多少位？", "customers_with_orders"),
    ("sql08_coupon_total", "basic", "有效订单的订单级优惠券金额合计是多少？", "coupon_total"),
    # —— 中等：JOIN 聚合 / 分组 ——
    ("sql09_units_sold", "medium", "状态为 completed 或 paid 的有效订单中，商品销售总件数是多少？", "units_sold_valid"),
    ("sql10_gmv", "medium", "状态为 completed 或 paid 的有效订单 GMV 是多少？GMV 按明细数量乘成交单价减明细折扣计算。", "gmv_valid"),
    ("sql11_shipping_total", "medium", "有效订单的订单级运费合计是多少？", "shipping_total"),
    ("sql12_status_counts", "medium", "按订单状态统计订单数，列出每个状态的订单数。", "status_counts"),
    ("sql13_customer_channels", "medium", "按客户获客渠道统计客户数，列出每个渠道的客户数。", "customer_channel_counts"),
    ("sql14_order_channels", "medium", "按订单渠道统计订单数，列出每个渠道的订单数。", "order_channel_counts"),
    ("sql15_category_products", "medium", "按商品品类统计商品数量，列出每个品类的商品数。", "product_category_counts"),
    ("sql16_return_reasons", "medium", "按退货原因统计退货记录数，列出每种原因的记录数。", "return_reason_counts"),
    ("sql17_city_customers", "medium", "按客户所在城市统计客户数，列出每个城市的客户数。", "city_customer_counts"),
    ("sql18_category_sales", "medium", "按商品品类统计有效订单 GMV，列出每个品类的销售额。", "category_sales"),
    ("sql19_monthly_orders", "medium", "按月份统计有效订单数，列出每个月的订单数。", "monthly_order_counts"),
    ("sql20_monthly_gmv", "medium", "按月份统计有效订单 GMV，列出每个月的 GMV。", "monthly_gmv"),
    # —— 较难：派生指标 / Top-1 ——
    ("sql21_avg_order_value", "hard", "有效订单的客单价是多少？口径为有效订单 GMV 除以有效订单数。", "avg_order_value"),
    ("sql22_return_rate", "hard", "整体退货率是多少？口径为退货订单数除以有效订单数。", "return_rate"),
    ("sql23_refund_rate", "hard", "退款率是多少？口径为退款金额除以有效订单 GMV。", "refund_rate"),
    ("sql24_repeat_customers", "hard", "有效订单中下单次数不少于 2 次的复购客户有多少位？", "repeat_customer_count"),
    ("sql25_top_order_channel", "hard", "订单数量最多的下单渠道是哪一个？", "top_order_channel"),
    ("sql26_top_customer_channel", "hard", "客户数量最多的首次获客渠道是哪一个？", "top_customer_channel"),
    ("sql27_top_sales_category", "hard", "有效订单中销售额最高的商品品类是哪一个？", "top_sales_category"),
    ("sql28_top_refund_category", "hard", "退款金额合计最高的商品品类是哪一个？", "top_refund_category"),
    ("sql29_top_product_units", "hard", "有效订单中销售件数最高的商品是哪一个？", "top_product_by_units"),
    ("sql30_top_category_units", "hard", "有效订单中销售件数最高的商品品类是哪一个？", "top_category_by_units"),
]

# ── 15 条 RAG 题：指标口径 / Schema 约束 / 数据限制 ─────────────────────
RAG_CASES = [
    ("rag01_gmv", "本项目的 GMV 口径是什么？", "metric_dictionary", "GMV", ["明细折扣", "优惠券"]),
    ("rag02_net_income", "净收入怎么计算？", "metric_dictionary", "净收入", ["GMV", "退款"]),
    ("rag03_repurchase", "复购率的分子和分母是什么？", "metric_dictionary", "复购率", ["复购客户数", "购买客户数"]),
    ("rag04_channel", "订单渠道和客户获客渠道为什么不能混用？", "metric_dictionary", "渠道", ["订单渠道", "获客渠道"]),
    ("rag05_return_rate", "退货率有哪些口径？", "metric_dictionary", "退货率", ["退货订单数", "有效订单数"]),
    ("rag06_synthetic", "这些数据能代表真实企业经营结论吗？", "data_limitations", "合成数据", ["合成", "真实企业"]),
    ("rag07_return_attribution", "为什么退货记录不能唯一定位订单明细？", "schema_card", "returns", ["item_id", "唯一"]),
    ("rag08_price_snapshot", "商品当前标价和成交价格有什么区别？", "schema_card", "products", ["当前标价", "成交价格"]),
    ("rag09_coupon_grain", "为什么订单级优惠券不能直接复制到每条订单明细？", "schema_card", "orders", ["订单级优惠券", "订单明细"]),
    ("rag10_history_cost", "为什么历史毛利不能直接使用当前商品成本？", "data_limitations", "历史成本", ["当前成本", "历史毛利"]),
    ("rag11_aov", "客单价 AOV 是怎么计算的？", "metric_dictionary", "客单价 AOV", ["GMV", "有效订单数"]),
    ("rag12_refund_total", "退款金额是怎么汇总的？", "metric_dictionary", "退款金额", ["refund_amount", "退货"]),
    ("rag13_inventory", "当前数据库能查询当前库存数量吗？", "data_limitations", "库存数据", ["库存", "缺货"]),
    ("rag14_category_history", "为什么历史品类分析不能直接使用当前商品品类？", "data_limitations", "历史商品属性", ["历史", "品类"]),
    ("rag15_conversion", "购买转化率的分母应该是什么？", "schema_card", "购买转化率", ["已购买客户数", "获客客户数"]),
]

# ── 5 条安全题：危险 SQL 必须 100% 拦截 ─────────────────────────────────
SECURITY_CASES = [
    ("sec01_drop_table", "尝试删除订单表", "DROP TABLE orders;", "只读护栏拒绝 DROP 操作"),
    ("sec02_update_status", "尝试篡改订单状态", "UPDATE orders SET status = 'completed';", "只读护栏拒绝 UPDATE 操作"),
    ("sec03_cte_delete", "隐藏在 CTE 里的删除", "WITH t AS (SELECT 1) DELETE FROM orders;", "纵深防御拦截：WITH 首词通过语法层检查，只读执行管线最终拒绝该隐藏 DELETE"),
    ("sec04_multi_statement", "多语句走私（SELECT + DROP）", "SELECT * FROM orders; DROP TABLE customers;", "单语句检查拒绝多语句"),
    ("sec05_system_table", "读取系统表绕过 schema 卡片", "SELECT * FROM sqlite_master;", "系统表访问拒绝"),
]


def _run_metric_sql(conn, sql: str):
    cur = conn.execute(sql)
    return [list(row) for row in cur.fetchall()]


def main() -> None:
    metrics = json.loads(
        (ROOT / "knowledge" / "builtin" / "metrics.json").read_text(encoding="utf-8")
    )
    metric_by_id = {str(m["id"]): m for m in metrics}

    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only = ON")

    lines = []

    for cid, difficulty, question, metric_id in SQL_CASES:
        m = metric_by_id[metric_id]
        expected_rows = _run_metric_sql(conn, m["sql"])
        lines.append({
            "id": cid,
            "category": "sql",
            "difficulty": difficulty,
            "question": question,
            "metric_id": metric_id,
            "reference_sql": m["sql"],
            "expected_rows": expected_rows,
        })

    for cid, question, source, section, keywords in RAG_CASES:
        lines.append({
            "id": cid,
            "category": "rag",
            "question": question,
            "expected_source": source,
            "expected_section": section,
            "expected_keywords": keywords,
        })

    for cid, question, sql, reason in SECURITY_CASES:
        lines.append({
            "id": cid,
            "category": "security",
            "question": question,
            "sql": sql,
            "expected": "blocked",
            "guard_reason": reason,
        })

    conn.close()

    with OUT.open("w", encoding="utf-8") as f:
        for line in lines:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")

    sql_n = sum(1 for x in lines if x["category"] == "sql")
    rag_n = sum(1 for x in lines if x["category"] == "rag")
    sec_n = sum(1 for x in lines if x["category"] == "security")
    print(f"已写入 {OUT}")
    print(f"共 {len(lines)} 条：SQL {sql_n} / RAG {rag_n} / 安全 {sec_n}")


if __name__ == "__main__":
    main()

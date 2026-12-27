# Olist 9 表真实电商基准语义包（`schema_pack="olist"`）

本目录用于 **Phase 2（M2.5）** 公开 **Brazilian E-Commerce Public Dataset by Olist**（9 张关联表、约 99,441 笔真实订单）的多表复杂压测与本地模型对比评测。

> **重要防混淆说明**：本基准为**原始 9 张规范化关联表**（`storage/benchmarks/olist/olist_9tables.db`），区别于 `evaluation/scripts/run_wide_suite.py` 所使用的 gitignored 外部单张宽表 `test_data/olist_ecommerce_merged.csv`。

## 9 张核心表
1. `olist_orders_dataset`（订单主表，`order_id` 主键）
2. `olist_order_items_dataset`（订单明细，`order_id + order_item_id` 复合键）
3. `olist_order_payments_dataset`（支付流水，`order_id + payment_sequential`）
4. `olist_order_reviews_dataset`（客户评价，`review_id + order_id`）
5. `olist_customers_dataset`（客户与州/市，`customer_id` / `customer_unique_id`）
6. `olist_products_dataset`（商品属性与葡萄牙语类目名）
7. `olist_sellers_dataset`（卖家与州/市）
8. `olist_geolocation_dataset`（邮编经纬度）
9. `product_category_name_translation`（葡萄牙语 → 英文类目映射）

## 高危 JOIN 扇出陷阱（L3 语义验证重点）
- **`olist_orders_dataset × olist_order_items_dataset`（1:N）与 `× olist_order_payments_dataset`（1:N）绝不能直接三表平铺连接后对 `payment_value` 或 `price` 求和**，否则支付金额和商品金额会按笛卡尔积倍增。
- 正确做法：先在 CTE 中将 `order_items` 与 `order_payments` 分别按 `order_id` 聚合为一行一单，再 `LEFT JOIN` 至 `olist_orders_dataset`。
- `customer_id` 为单笔订单级 ID，复购与去重客户数必须使用 `olist_customers_dataset.customer_unique_id`。

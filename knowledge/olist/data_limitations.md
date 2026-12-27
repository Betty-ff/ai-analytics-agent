# Olist 9 表基准数据口径与限制说明

1. **有效订单口径**：Olist 基准默认以 `order_status = 'delivered'` 作为有效成交订单；`canceled`、`unavailable` 不计入有效 GMV。
2. **JOIN 扇出红线**：`olist_order_items_dataset`（1:N 商品明细）与 `olist_order_payments_dataset`（1:N 支付拆分）不可直接三表平铺连接后对 `price`、`freight_value` 或 `payment_value` 求和，必须先在 CTE 中按 `order_id` 预聚合。
3. **客户去重口径**：`olist_customers_dataset.customer_id` 为单笔订单级代理键，复购分析与真实客户数必须使用 `customer_unique_id`。
4. **成本与毛利缺失**：Olist 原始 9 表不含商品进价/成本字段，无法计算毛利或毛利率，相关问题必须明确告知数据限制，不得编造。
5. **类目语言**：`olist_products_dataset.product_category_name` 为葡萄牙语，展示时应 `LEFT JOIN product_category_name_translation` 映射为英文类目。

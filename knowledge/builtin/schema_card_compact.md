# 电商 SQLite 当前 Schema

只允许使用下列当前字段。`orders.status` 实际包含
`completed`、`paid`、`cancelled`、`refunded` 四种取值。
“有效订单”只在指标需要时过滤为 `completed`、`paid`，不能据此认为其他状态不存在。

## customers

粒度：一行一位客户。  
主键：`customer_id`。  
字段：`customer_id` INTEGER、`customer_name` TEXT、`city` TEXT、
`register_date` TEXT、`channel` TEXT。

`channel` 是客户首次获客渠道。

## products

粒度：一行一种商品。  
主键：`product_id`。  
字段：`product_id` INTEGER、`product_name` TEXT、`category` TEXT、
`unit_price` REAL、`cost` REAL。

`unit_price` 和 `cost` 是当前属性，不是历史快照。

## orders

粒度：一行一笔订单。  
主键：`order_id`。  
外键：`customer_id → customers.customer_id`。  
字段：`order_id` INTEGER、`customer_id` INTEGER、`order_date` TEXT、
`status` TEXT、`channel` TEXT、`coupon_amount` REAL、`shipping_fee` REAL。

`status` 的全部取值：`completed`、`paid`、`cancelled`、`refunded`。  
`orders.channel` 是订单渠道。

## order_items

粒度：一行一条订单商品明细。  
主键：`item_id`。  
外键：`order_id → orders.order_id`、`product_id → products.product_id`。  
字段：`item_id` INTEGER、`order_id` INTEGER、`product_id` INTEGER、
`quantity` INTEGER、`unit_price` REAL、`discount_amount` REAL。

`order_id + product_id` 不是唯一键。

## returns

粒度：一行一次订单-商品退货事件。  
主键：`return_id`。  
外键：`order_id → orders.order_id`、`product_id → products.product_id`。  
字段：`return_id` INTEGER、`order_id` INTEGER、`product_id` INTEGER、
`return_date` TEXT、`reason` TEXT、`quantity` INTEGER、`refund_amount` REAL。

`returns` 当前没有 `item_id`。

## 连接规则

- `orders.customer_id = customers.customer_id`
- `order_items.order_id = orders.order_id`
- `order_items.product_id = products.product_id`
- `returns.order_id = orders.order_id`
- `returns.product_id = products.product_id`

## 指标规则

- 订单数：`COUNT(DISTINCT orders.order_id)`。
- 商品销量：`SUM(order_items.quantity)`。
- GMV：`SUM(order_items.quantity * order_items.unit_price - order_items.discount_amount)`。
- 有效订单：`orders.status IN ('completed', 'paid')`。
- 客户数：`COUNT(DISTINCT customers.customer_id)`。
- 退款金额：`SUM(returns.refund_amount)`。

订单级优惠券和运费只能出现在订单粒度，不能复制到明细行后求和。


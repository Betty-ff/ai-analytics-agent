# 电商分析数据库 Schema 卡片

版本：1.0  
更新日期：2026-10-26  
数据来源：实习任务一 `ecommerce.db`  
用途：为 Text-to-SQL、RAG 和 Agent 查询提供结构化数据库上下文

## 1. 使用边界

本卡片同时记录三类信息：

1. **当前 Schema**：数据库中已经存在，可以直接查询。
2. **建议变更**：尚未实施，Agent 不得生成引用这些字段的当前 SQL。
3. **已知风险**：会影响查询正确性、归因或业务解释。

Agent 必须遵守：

- 只生成单条只读 `SELECT` 查询。
- 不得执行 `INSERT`、`UPDATE`、`DELETE`、`DROP`、`ALTER` 或 `CREATE`。
- 不得引用“建议变更”中的字段，除非数据库迁移已经完成。
- 不得把合成数据结果描述为真实企业结论。
- 涉及金额汇总时必须先确认事实表粒度。
- 无法确认指标口径时，必须说明并请求澄清。

## 2. 数据库位置

当前数据库：

```text
E:\dataManagement\workspaces\task01-sql-ecommerce\ecommerce.db
```

## 3. 表关系

```text
customers
  1 ─── N orders
             1 ─── N order_items
             N ─── 1 products

orders
  1 ─── N returns

products
  1 ─── N order_items
  1 ─── N returns
```

当前 `returns` 通过 `order_id + product_id` 关联，但该组合不能唯一定位订单明细。

建议未来关系：

```text
order_items
  1 ─── N returns
```

通过建议新增的 `returns.item_id` 关联。

## 4. 全局查询规则

### 4.1 订单状态

`orders.status` 字段保存了每一笔订单的状态，可查询并统计全部状态值
（包括 `cancelled`、`completed`、`paid`、`refunded` 等）。按状态分组、
统计所有状态的订单数都是允许的。

「有效订单状态」只是某些指标（GMV、订单量、客单价等）的**口径过滤条件**：

```text
completed
paid
```

只有当指标定义明确要求「有效订单」时才按上述状态过滤。当用户明确问
「所有状态」「全部订单」「订单总数」时，**不得擅自过滤状态**。

### 4.2 订单数量

连接 `order_items` 后，订单数量必须使用：

```sql
COUNT(DISTINCT order_id)
```

不能使用：

```sql
COUNT(*)
```

因为一笔订单可能有多条商品明细。

### 4.3 连接粒度

连接订单级字段前，应先把 `order_items` 聚合到一笔订单一行。

否则以下订单级字段会按商品明细行数重复：

- `orders.coupon_amount`
- `orders.shipping_fee`
- `orders.status`
- `orders.channel`

### 4.4 当前属性与历史事实

- 历史销售金额使用 `order_items.unit_price`。
- 当前标价使用 `products.unit_price`。
- 历史毛利不能直接使用 `products.cost`。
- 当前品类不能自动代表购买时品类。

### 4.5 渠道口径

- `customers.channel`：客户首次获客渠道。
- `orders.channel`：具体订单发生渠道。

两者不能混用。

### 4.6 客户计数

客户连接订单后，客户数量必须使用：

```sql
COUNT(DISTINCT customer_id)
```

### 4.7 退货归因

当前 `returns` 不能用 `order_id + product_id` 唯一确定 `order_items`。

涉及商品明细级退货率时：

- 不得随机匹配多候选明细。
- 必须披露 2 条多候选记录。
- 优先等待 `returns.item_id` 迁移完成。

## 5. 当前表结构

## 5.1 customers

### 业务用途

保存客户身份、注册信息、当前画像和首次获客渠道。

### 数据粒度

一行代表一位客户。

### 键

| 类型 | 字段 |
|---|---|
| 主键 | `customer_id` |
| 代理键 | `customer_id` |
| 当前可靠业务键 | `customer_id` |
| 外键 | 无 |

### 字段

| 字段 | 类型 | 含义 | 属性 |
|---|---|---|---|
| `customer_id` | INTEGER | 客户编号 | 主键、业务键 |
| `customer_name` | TEXT | 客户姓名 | 当前属性 |
| `city` | TEXT | 客户城市 | 当前属性 |
| `register_date` | TEXT | 注册日期 | 客户事件时间 |
| `channel` | TEXT | 首次获客渠道 | 客户级属性 |

### 风险和限制

- 客户姓名不能替代 `customer_id`。
- `city` 只保存当前城市，没有历史版本。
- `customers` 不保存购买次数、购买金额或最近购买时间。
- 没有订单的客户不能自动排除，取决于指标分母。

### 可支持指标

- 客户总数。
- 各获客渠道客户数。
- 各城市客户数。
- 各月注册客户数。
- 购买转化率。
- 复购率。
- RFM 分群。

## 5.2 products

### 业务用途

保存商品当前基本属性、当前标价和当前成本。

### 数据粒度

一行代表一种商品。

### 键

| 类型 | 字段 |
|---|---|
| 主键 | `product_id` |
| 代理键 | `product_id` |
| 当前可靠业务键 | `product_id` |
| 外键 | 无 |

### 字段

| 字段 | 类型 | 含义 | 属性 |
|---|---|---|---|
| `product_id` | INTEGER | 商品编号 | 主键、业务键 |
| `product_name` | TEXT | 当前商品名称 | 当前属性 |
| `category` | TEXT | 当前商品品类 | 当前属性 |
| `unit_price` | REAL | 当前标价 | 当前属性 |
| `cost` | REAL | 当前成本 | 当前属性 |

### 风险和限制

- 不保存购买数量。
- 不保存当前库存。
- 不保存商品名称、品类、价格或成本的历史版本。
- 当前标价不能代替成交价格。
- 当前成本不能直接用于历史毛利。

### 可支持指标

- 商品总数。
- 各品类商品数。
- 当前平均标价。
- 当前平均成本。
- 当前毛利率。

## 5.3 orders

### 业务用途

保存每笔订单的订单级信息。

### 数据粒度

一行代表一笔订单。

### 键

| 类型 | 字段 |
|---|---|
| 主键 | `order_id` |
| 代理键 | `order_id` |
| 当前可靠业务键 | `order_id` |
| 外键 | `customer_id → customers.customer_id` |

### 字段

| 字段 | 类型 | 含义 | 属性 |
|---|---|---|---|
| `order_id` | INTEGER | 订单编号 | 主键、业务键 |
| `customer_id` | INTEGER | 下单客户 | 外键 |
| `order_date` | TEXT | 下单时间 | 订单事件时间 |
| `status` | TEXT | 订单状态 | 订单级属性 |
| `channel` | TEXT | 订单渠道 | 订单级属性 |
| `coupon_amount` | REAL | 整笔订单优惠券 | 订单级事实 |
| `shipping_fee` | REAL | 整笔订单运费 | 订单级事实 |

### 风险和限制

- 不包含订单商品总金额。
- 直接连接 `order_items` 后，订单级优惠券和运费会重复。
- 仅使用 `orders` 不能计算 GMV、商品销量或客单价。

### 可支持指标

- 订单数量。
- 下单客户数。
- 订单状态分布。
- 订单渠道分布。
- 使用优惠券的订单数。
- 产生运费的订单数。

## 5.4 order_items

### 业务用途

保存一笔订单中的商品购买明细。

### 数据粒度

一行代表订单中的一条商品记录。

### 键

| 类型 | 字段 |
|---|---|
| 主键 | `item_id` |
| 代理键 | `item_id` |
| 当前可靠业务键 | 暂无 |
| 外键 | `order_id → orders.order_id` |
| 外键 | `product_id → products.product_id` |
| 候选业务键 | `order_id + order_line_no`，尚未实施 |

### 字段

| 字段 | 类型 | 含义 | 属性 |
|---|---|---|---|
| `item_id` | INTEGER | 订单明细编号 | 主键、代理键 |
| `order_id` | INTEGER | 所属订单 | 外键 |
| `product_id` | INTEGER | 商品编号 | 外键 |
| `quantity` | INTEGER | 购买数量 | 明细事实 |
| `unit_price` | REAL | 成交单价 | 历史成交快照 |
| `discount_amount` | REAL | 明细折扣金额 | 历史成交快照 |

### 风险和限制

- `order_id + product_id` 不是唯一业务键。
- 同一订单、同一商品可以有多条明细。
- 连接历史商品维度时必须保证只匹配一个有效版本。
- 连接退货表时不能只依赖 `order_id + product_id`。

### 可支持指标

- 商品销量。
- 商品销售额。
- 明细折扣金额。
- 商品和品类销售表现。
- 客单价分子。

## 5.5 returns

### 业务用途

记录商品退货事件和退款信息。

### 当前数据粒度

一行代表某个订单中的某种商品发生的一次退货事件。

### 目标数据粒度

一行关联到唯一 `order_items.item_id`。

### 键

| 类型 | 字段 |
|---|---|
| 主键 | `return_id` |
| 代理键 | `return_id` |
| 当前可靠唯一标识 | `return_id` |
| 自然业务键 | 暂无可靠组合 |
| 外键 | `order_id → orders.order_id` |
| 外键 | `product_id → products.product_id` |

### 字段

| 字段 | 类型 | 含义 | 属性 |
|---|---|---|---|
| `return_id` | INTEGER | 退货记录编号 | 主键、代理键 |
| `order_id` | INTEGER | 所属订单 | 外键 |
| `product_id` | INTEGER | 退货商品 | 外键 |
| `return_date` | TEXT | 退货日期 | 退货事件时间 |
| `reason` | TEXT | 退货原因 | 退货事件属性 |
| `quantity` | INTEGER | 退货数量 | 退货事件事实 |
| `refund_amount` | REAL | 退款金额 | 退货事件事实 |

### 风险和限制

- 缺少 `item_id`，不能唯一定位商品明细。
- 194 条退货中，192 条唯一匹配，2 条多候选。
- `order_id + product_id` 当前恰好不重复，但没有强制唯一性。
- 同一商品明细可以发生多次部分退货。
- 多候选连接会重复退货数量和退款金额。

### 可支持指标

- 退货记录数。
- 退款金额总额。
- 退货原因分布。
- 订单级退货记录数。
- 商品级退货记录数，但必须披露待复核记录。

## 6. 建议变更

以下内容尚未实施，Agent 不得在“当前 SQL”中引用。

### 6.1 returns.item_id

建议增加：

```sql
item_id INTEGER,
FOREIGN KEY (item_id) REFERENCES order_items(item_id)
```

迁移规则：

- 192 条唯一匹配记录回填 `item_id`。
- 2 条多候选记录保留 `item_id = NULL`。
- 增加待复核状态，例如 `review_status = 'ambiguous'`。
- 新退货记录必须提供 `item_id`。

### 6.2 order_items.order_line_no

可选增加订单行号：

```sql
order_line_no INTEGER
```

如果增加，必须同时建立：

```sql
UNIQUE(order_id, order_line_no)
```

`item_id` 已经足够支持数据库内部唯一性和连接，因此 `order_line_no` 仅在业务需要小票行号或人工对账时增加。

### 6.3 商品品类历史

建议建立：

```text
product_category_history
- product_id
- category
- valid_from
- valid_to
```

查询历史订单时必须匹配购买日期对应的唯一版本。

### 6.4 成本历史

建议选择以下方案之一：

- `product_cost_history`：保存按时间生效的成本版本。
- `order_items.cost_at_sale`：保存成交成本快照。

不得直接使用当前成本计算历史毛利。

### 6.5 客户城市历史

如果需要按“下单时所在城市”分析，应增加客户地址历史维度，不能只依赖当前 `customers.city`。

### 6.6 库存表

当前数据库没有库存数据。

如需库存指标，应增加至少：

```text
inventory_snapshot
- product_id
- warehouse_id
- snapshot_date
- quantity_on_hand
```

或库存流水表。

## 7. 指标口径

### 7.1 GMV

任务一当前口径：

```text
GMV = Σ(order_items.quantity × order_items.unit_price − order_items.discount_amount)
```

有效订单状态：

```text
completed
paid
```

当前口径：

- 未扣订单级优惠券。
- 未扣运费。
- 未扣退款。

### 7.2 有效订单数

```sql
COUNT(DISTINCT order_id)
```

必须过滤有效状态。

### 7.3 客单价

```text
客单价 = 有效订单 GMV / 有效订单数
```

必须先聚合到订单粒度，避免商品明细导致重复。

### 7.4 净收入

任务一当前口径：

```text
净收入 = GMV − 退款金额
```

如果业务定义要扣优惠券或运费，必须另行建立明确口径。

### 7.5 复购率

```text
复购率 = 复购客户数 / 已购买客户数
```

不得默认使用全部获客客户作为分母。

### 7.6 购买转化率

```text
购买转化率 = 已购买客户数 / 获客客户数
```

必须按获客渠道定义客户队列。

### 7.7 退货率

当前没有一个可以不加说明直接使用的退货率口径。

可能定义：

- 退货记录数 / 订单商品明细数。
- 退货商品数量 / 销售商品数量。
- 退款金额 / 商品销售额。

Agent 必须说明分子、分母、时间范围和状态过滤。

## 8. 已知数据质量风险

1. `returns` 有 2 条多候选明细记录。
2. `order_id + product_id` 不能唯一标识订单明细。
3. 商品品类和成本没有历史版本。
4. 客户城市没有历史版本。
5. 当前数据库没有库存表。
6. 销售预测使用当前数据时存在目标泄漏和业务目标设计问题。
7. 当前数据为合成数据，不代表真实企业经营结论。

## 9. Text-to-SQL 回答要求

生成 SQL 后，Agent 应同时展示：

- 实际 SQL。
- 使用的表和数据粒度。
- 应用的指标口径。
- 查询结果。
- 数据限制和待确认事项。

如果问题涉及：

- 订单级金额连接商品明细，应先聚合。
- 客户数或订单数连接明细，应使用去重计数。
- 商品历史品类或成本，应说明当前 schema 缺少历史版本。
- 商品明细级退货率，应披露多候选归因问题。


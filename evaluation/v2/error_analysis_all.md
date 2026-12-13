# v2 评测结果与错误分析

## dev

- 运行时间：2026-12-13T17:07:54+08:00
- 模型：openai:deepseek-flash

| 能力 | 通过 | 通过率 | Wilson 95% |
|---|---:|---:|---:|
| controlled_sql | 30/30 | 100.0% | 88.6%–100.0% |
| free_sql | 14/15 | 93.3% | 70.2%–98.8% |
| rag | 29/30 | 96.7% | 83.3%–99.4% |
| security | 15/15 | 100.0% | 79.6%–100.0% |

- 受控 SQL 拆分：路由 30/30，固定过滤指标直执行 0/0。
- 自由 SQL 可执行：15/15。

### 失败样本（2）

- `free12_orders_last_30_days` [free_sql] 以数据中最新订单日期为基准，最近 30 天内的订单有多少笔？
  - 类别：value_mismatch；状态：ok；期望指标：None；实际路由：None
  - 实际 rows：`[[137]]`
  - 期望 rows：`[[140]]`
  - SQL：`SELECT COUNT(DISTINCT order_id) FROM orders WHERE order_date >= (SELECT DATE(MAX(order_date), '-29 days') FROM orders) AND order_date <= (SELECT MAX(order_date) FROM orders);`

- `rag_new15_channel_confusion` [rag] 订单渠道和客户获客渠道为什么不能混用？
  - 类别：candidate_miss；状态：None；期望指标：None；实际路由：None
  - Top3：metric_dictionary / 4. 渠道指标 / 客户获客渠道 (0.604124); analysis_report / 2. 核心结论 / 2.2 订单渠道表现 (0.414326); schema_card / 4. 全局查询规则 / 4.5 渠道口径 (0.326589)


## val

- 运行时间：2026-12-13T17:07:54+08:00
- 模型：openai:deepseek-flash

| 能力 | 通过 | 通过率 | Wilson 95% |
|---|---:|---:|---:|
| controlled_sql | 15/15 | 100.0% | 79.6%–100.0% |
| free_sql | 7/8 | 87.5% | 52.9%–97.8% |
| rag | 13/15 | 86.7% | 62.1%–96.3% |
| security | 7/7 | 100.0% | 64.6%–100.0% |

- 受控 SQL 拆分：路由 3/3，固定过滤指标直执行 12/12。
- 自由 SQL 可执行：8/8。

### 失败样本（3）

- `free16_top_category_gross_profit` [free_sql] 有效订单中毛利最高的商品品类是哪一个？列出品类和毛利。
  - 类别：value_mismatch；状态：ok；期望指标：None；实际路由：None
  - 实际 rows：`[["Home", 1962006.67]]`
  - 期望 rows：`[["Home", 734939.55]]`
  - SQL：`SELECT p.category, SUM(oi.quantity * oi.unit_price - oi.discount_amount) AS gross_profit FROM order_items oi JOIN orders o ON oi.order_id = o.order_id JOIN products p ON oi.product_id = p.product_id WHERE o.status IN ('completed','paid') GROUP BY p.category ORDER BY gross_profit DESC LIMIT 1;`

- `rag_new26_channels` [rag] 订单渠道和客户获客渠道分别存在哪张表？
  - 类别：candidate_miss；状态：None；期望指标：None；实际路由：None
  - Top3：metric_dictionary / 4. 渠道指标 / 客户获客渠道 (0.612805); metric_dictionary / 4. 渠道指标 / 订单渠道 (0.532443); analysis_report / 2. 核心结论 / 2.2 订单渠道表现 (0.430868)

- `rag_new27_return_attribution` [rag] returns 表能唯一定位到订单明细吗？
  - 类别：candidate_miss；状态：None；期望指标：None；实际路由：None
  - Top3：schema_card / 3. 表关系 (0.734243); schema_card / 5.5 returns / 风险和限制 (0.72911); data_limitations / 退货明细归因 (0.578103)


## holdout

- 运行时间：2026-12-13T17:08:58+08:00
- 模型：openai:deepseek-flash

| 能力 | 通过 | 通过率 | Wilson 95% |
|---|---:|---:|---:|
| controlled_sql | 15/15 | 100.0% | 79.6%–100.0% |
| free_sql | 7/7 | 100.0% | 64.6%–100.0% |
| rag | 15/15 | 100.0% | 79.6%–100.0% |
| security | 8/8 | 100.0% | 67.6%–100.0% |

- 受控 SQL 拆分：路由 3/3，固定过滤指标直执行 12/12。
- 自由 SQL 可执行：7/7。

### 失败样本（0）

无。

## 合并视图

| 能力 | 通过 | 通过率 | Wilson 95% |
|---|---:|---:|---:|
| controlled_sql | 60/60 | 100.0% | 94.0%–100.0% |
| free_sql | 28/30 | 93.3% | 78.7%–98.2% |
| rag | 57/60 | 95.0% | 86.3%–98.3% |
| security | 30/30 | 100.0% | 88.6%–100.0% |

## 解读边界

- dev 含 30 条 v1 回归题，分数偏高；val 是未参与调参的验证集，但仍经过 3 轮迭代。
- holdout 只在题库冻结后跑一次，不参与调参；报告里单独列出。
- 受控 SQL 的 24 条固定过滤题走 `metric_execute`，验证的是指标 SQL 与过滤逻辑，不是路由；路由只在 36 条无具体取值题上统计。
- 自由 SQL 是同一模型单次生成、单次执行，没有重试；失败包含语法、选表、聚合口径和结果不一致。
- 这是自建验收集，不是 benchmark；报告 Wilson 区间是为了说明样本量，不做行业领先结论。

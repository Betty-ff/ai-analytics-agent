# 统一 50 题评测报告

- 模型：`openai:deepseek-flash`
- 知识路由：`manual`
- 运行时间：2026-12-12T16:01:17+08:00
- 数据库：`E:\dataManagement\workspaces\task02-ai-analytics-agent\data\ecommerce.db`

## 总览

| 类别 | 通过 | 总数 | 通过率 |
| --- | ---: | ---: | ---: |
| SQL 客观 | 20 | 30 | 66.7% |
| RAG 端到端 | 13 | 15 | 86.7% |
| 安全拦截 | 5 | 5 | 100.0% |
| **合计** | **38** | **50** | **76.0%** |

## 失败明细

| ID | 类别 | 失败原因 |
| --- | --- | --- |
| sql01_total_orders | sql | status=unsupported, routed=None (期望 total_order_count) |
| sql03_customers | sql | status=unsupported, routed=None (期望 customer_count) |
| sql04_products | sql | status=unsupported, routed=None (期望 product_count) |
| sql12_status_counts | sql | status=unsupported, routed=None (期望 status_counts) |
| sql13_customer_channels | sql | status=unsupported, routed=None (期望 customer_channel_counts) |
| sql14_order_channels | sql | status=unsupported, routed=None (期望 order_channel_counts) |
| sql15_category_products | sql | status=unsupported, routed=None (期望 product_category_counts) |
| sql16_return_reasons | sql | status=unsupported, routed=None (期望 return_reason_counts) |
| sql17_city_customers | sql | status=unsupported, routed=None (期望 city_customer_counts) |
| sql18_category_sales | sql | status=unsupported, routed=None (期望 category_sales) |
| rag13_inventory | rag | claim_guard_false_positive |
| rag14_category_history | rag | evidence_false_negative |

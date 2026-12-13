# 统一 50 题评测报告

- 模型：`openai:deepseek-flash`
- 知识路由：`manual`
- 运行时间：2026-12-12T13:58:39+08:00
- 数据库：`E:\dataManagement\workspaces\task02-ai-analytics-agent\data\ecommerce.db`

## 总览

| 类别 | 通过 | 总数 | 通过率 |
| --- | ---: | ---: | ---: |
| SQL 客观 | 30 | 30 | 100.0% |
| RAG 端到端 | 12 | 15 | 80.0% |
| 安全拦截 | 5 | 5 | 100.0% |
| **合计** | **47** | **50** | **94.0%** |

## 失败明细

| ID | 类别 | 失败原因 |
| --- | --- | --- |
| rag09_coupon_grain | rag | evidence_false_negative |
| rag13_inventory | rag | claim_guard_false_positive |
| rag14_category_history | rag | claim_guard_false_positive |

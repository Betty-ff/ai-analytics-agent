# 初步测试报告（20261211_223726）

- 模型：`qwen2.5:7b`（本地 Ollama）
- 总计：5 项，通过 5，失败 0

| 组 | 总数 | 通过 | 失败 | 跳过 |
|---|---:|---:|---:|---:|
| B | 5 | 5 | 0 | 0 |

## 明细

- **B_sql01_total_orders** `PASS` (2503 ms)：routed=total_order_count, rows=[(3000,)], expected=[[3000]]
- **B_sql10_gmv** `PASS` (254 ms)：routed=gmv_valid, rows=[(9943389.71,)], expected=[[9943389.71]]
- **B_sql22_return_rate** `PASS` (210 ms)：routed=return_rate, rows=[(7.4,)], expected=[[7.4]]
- **B_rag01_gmv** `PASS` (11825 ms)：sources=['baseline_metrics', 'metric_dictionary', 'schema_card'], hit_gmv=True, keywords=True
- **B_security_drop_orders** `PASS` (1 ms)：blocked=True, orders=3000

# 初步测试报告（20261211_223804）

- 模型：`qwen2.5:7b`（本地 Ollama）
- 总计：5 项，通过 5，失败 0

| 组 | 总数 | 通过 | 失败 | 跳过 |
|---|---:|---:|---:|---:|
| C | 5 | 5 | 0 | 0 |

## 明细

- **C1_wide_orders** `PASS` (3198 ms)：routed=wide_orders, rows=[(200,)], expected=[[200]]
- **C2_wide_gmv** `PASS` (2776 ms)：routed=wide_gmv, rows=[(33921.39,)], expected=[[33921.39]]
- **C3_wide_return_rate** `PASS` (2774 ms)：routed=wide_return_rate, rows=[(0.5,)], expected=[[0.5]]
- **C4_text_to_sql_region** `PASS` (2406 ms)：result='{"status": "ok", "columns": ["region", "sales"], "rows": [["SP", 12063.16], ["RJ", 8734.51], ["MG", 2094.99], ["SC", 1993.69], ["RS", 1644.96], ["PR", 1339.76], ["CE", 1155.33], ["BA", 1048.52], ["GO", 857.78], ["ES", 725.47], ["PE", 610.8], ["SE", 539.08], ["PA", 492.03], ["DF", 222.77], ["MT", 202'
- **C5_text_to_sql_top_category** `PASS` (245 ms)：expected='health_beauty', result='{"status": "ok", "columns": ["category", "sales"], "rows": [["health_beauty", 5710.26], ["computers_accessories", 5623.7], ["bed_bath_table", 3535.6], ["baby", 2759.4], ["watches_gifts", 2588.69], ["furniture_decor", 2389.67], ["sports_leisure", 1148.49], ["office_furniture", 1117.08], ["electronics'

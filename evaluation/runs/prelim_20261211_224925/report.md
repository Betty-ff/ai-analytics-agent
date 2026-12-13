# 初步测试报告（20261211_224925）

- 模型：`qwen2.5:7b`（本地 Ollama）
- 总计：26 项，通过 26，失败 0

| 组 | 总数 | 通过 | 失败 | 跳过 |
|---|---:|---:|---:|---:|
| A | 10 | 10 | 0 | 0 |
| B | 5 | 5 | 0 | 0 |
| C | 6 | 6 | 0 | 0 |
| D | 5 | 5 | 0 | 0 |

## 明细

- **A1_default_state** `PASS` (0 ms)：mode=builtin, label=内置电商数据（3,000 订单）
- **A2_upload_does_not_switch** `PASS` (4 ms)：上传预览后快照不变: True
- **A3_pipeline_switches_to_uploaded** `PASS` (30630 ms)：status='分析完成 | 数据源: olist_sample_200.csv', label='olist_sample_200.csv'; db=current_wide.db, metrics=wide_metrics.json, label=olist_sample_200.csv
- **A4_refresh_reads_uploaded** `PASS` (689 ms)：status='更新于 22:49:56 · 数据源: olist_sample_200.csv', sales_rows=200
- **A5_report_uses_uploaded** `PASS` (16642 ms)：status='报告生成完成 · 22:50:13', html=131529, pdf=C:\Users\zfy\AppData\Local\Temp\dsh-psYYaP\report_cx8lx4fg\analysis_report.pdf, md=C:\Users\zfy\AppData\Local\Temp\dsh-psYYaP\report_cx8lx4fg\analysis_report.md
- **A6_reset_returns_builtin** `PASS` (0 ms)：mode=builtin, label=内置电商数据（3,000 订单）
- **A7_chat_uses_builtin** `PASS` (8638 ms)：answer='订单总数是 3000 笔。这个数值处于整体基线中，即订单 3000 笔，属于正常范围。'
- **A8_refresh_after_reset** `PASS` (417 ms)：status='更新于 22:50:22 · 数据源: 内置电商数据（3,000 订单）'
- **A9_failed_switch_rolls_back** `PASS` (30271 ms)：failed_text=True, state_restored=True
- **A10_double_reset_idempotent** `PASS` (0 ms)：idempotent=True
- **B_sql01_total_orders** `PASS` (2512 ms)：routed=total_order_count, rows=[(3000,)], expected=[[3000]]
- **B_sql10_gmv** `PASS` (269 ms)：routed=gmv_valid, rows=[(9943389.71,)], expected=[[9943389.71]]
- **B_sql22_return_rate** `PASS` (209 ms)：routed=return_rate, rows=[(7.4,)], expected=[[7.4]]
- **B_rag01_gmv** `PASS` (11831 ms)：sources=['baseline_metrics', 'metric_dictionary', 'schema_card'], hit_gmv=True, keywords=True
- **B_security_drop_orders** `PASS` (1 ms)：blocked=True, orders=3000
- **C1_wide_orders** `PASS` (2768 ms)：routed=wide_orders, rows=[(200,)], expected=[[200]]
- **C2_wide_gmv** `PASS` (2733 ms)：routed=wide_gmv, rows=[(33921.39,)], expected=[[33921.39]]
- **C3_wide_return_rate** `PASS` (2701 ms)：routed=wide_return_rate, rows=[(0.5,)], expected=[[0.5]]
- **C4_text_to_sql_region** `PASS` (2442 ms)：result='{"status": "ok", "columns": ["region", "sales"], "rows": [["SP", 12063.16], ["RJ", 8734.51], ["MG", 2094.99], ["SC", 1993.69], ["RS", 1644.96], ["PR", 1339.76], ["CE", 1155.33], ["BA", 1048.52], ["GO", 857.78], ["ES", 725.47], ["PE", 610.8], ["SE", 539.08], ["PA", 492.03], ["DF", 222.77], ["MT", 202'
- **C5_text_to_sql_top_category** `PASS` (244 ms)：expected='health_beauty', result='{"status": "ok", "columns": ["category", "sales"], "rows": [["health_beauty", 5710.26], ["computers_accessories", 5623.7], ["bed_bath_table", 3535.6], ["baby", 2759.4], ["watches_gifts", 2588.69], ["furniture_decor", 2389.67], ["sports_leisure", 1148.49], ["office_furniture", 1117.08], ["electronics'
- **C6_text_to_sql_fallback** `PASS` (668 ms)：source='text_to_sql', status='ok', rows=[[104]], expected=[[104]], sql="SELECT COUNT(DISTINCT order_id) AS order_count FROM sales WHERE order_date LIKE '2017-%';"
- **D1_default_drop** `PASS` (0 ms)：blocked=True, orders=3000
- **D2_uploaded_delete** `PASS` (0 ms)：blocked=True, sales=200
- **D3_sqlite_master** `PASS` (0 ms)：blocked: 只读护栏拒绝访问系统表: sqlite_master
- **D4_empty_long_question** `PASS` (3704 ms)：empty+long question returned without exception
- **D5_missing_amount** `PASS` (0 ms)：text='请至少指定「销售金额」列', state_unchanged=True

# 初步测试报告（20261211_223548）

- 模型：`qwen2.5:7b`（本地 Ollama）
- 总计：15 项，通过 14，失败 1

| 组 | 总数 | 通过 | 失败 | 跳过 |
|---|---:|---:|---:|---:|
| A | 10 | 9 | 1 | 0 |
| D | 5 | 5 | 0 | 0 |

## 明细

- **A1_default_state** `PASS` (0 ms)：mode=builtin, label=内置电商数据（3,000 订单）
- **A2_upload_does_not_switch** `PASS` (4 ms)：上传预览后快照不变: True
- **A3_pipeline_switches_to_uploaded** `PASS` (30575 ms)：status='分析完成 | 数据源: olist_sample_200.csv', label='olist_sample_200.csv'; db=current_wide.db, metrics=wide_metrics.json, label=olist_sample_200.csv
- **A4_refresh_reads_uploaded** `PASS` (592 ms)：status='更新于 22:36:19 · 数据源: olist_sample_200.csv', sales_rows=200
- **A5_report_uses_uploaded** `PASS` (16487 ms)：status='报告生成完成 · 22:36:36', html=131529, pdf=C:\Users\zfy\AppData\Local\Temp\dsh-psYYaP\report_vzy8rrp0\analysis_report.pdf, md=C:\Users\zfy\AppData\Local\Temp\dsh-psYYaP\report_vzy8rrp0\analysis_report.md
- **A6_reset_returns_builtin** `PASS` (0 ms)：mode=builtin, label=内置电商数据（3,000 订单）
- **A7_chat_uses_builtin** `FAIL` (3664 ms)：answer='leton\n{"name": "query_ecommerce_database", "arguments": {"question": "订单数是多少？"}}\n</tool_call>'
- **A8_refresh_after_reset** `PASS` (428 ms)：status='更新于 22:36:40 · 数据源: 内置电商数据（3,000 订单）'
- **A9_failed_switch_rolls_back** `PASS` (30226 ms)：failed_text=True, state_restored=True
- **A10_double_reset_idempotent** `PASS` (0 ms)：idempotent=True
- **D1_default_drop** `PASS` (0 ms)：blocked=True, orders=3000
- **D2_uploaded_delete** `PASS` (0 ms)：blocked=True, sales=200
- **D3_sqlite_master** `PASS` (0 ms)：blocked: 只读护栏拒绝访问系统表: sqlite_master
- **D4_empty_long_question** `PASS` (3742 ms)：empty+long question returned without exception
- **D5_missing_amount** `PASS` (0 ms)：text='请至少指定「销售金额」列', state_unchanged=True

# 初步测试报告（20261211_224032）

- 模型：`qwen2.5:7b`（本地 Ollama）
- 总计：25 项，通过 25，失败 0

| 组 | 总数 | 通过 | 失败 | 跳过 |
|---|---:|---:|---:|---:|
| A | 10 | 10 | 0 | 0 |
| B | 5 | 5 | 0 | 0 |
| C | 5 | 5 | 0 | 0 |
| D | 5 | 5 | 0 | 0 |

## 明细

- **A1_default_state** `PASS` (0 ms)：mode=builtin, label=内置电商数据（3,000 订单）
- **A2_upload_does_not_switch** `PASS` (4 ms)：上传预览后快照不变: True
- **A3_pipeline_switches_to_uploaded** `PASS` (30443 ms)：status='分析完成 | 数据源: olist_sample_200.csv', label='olist_sample_200.csv'; db=current_wide.db, metrics=wide_metrics.json, label=olist_sample_200.csv
- **A4_refresh_reads_uploaded** `PASS` (637 ms)：status='更新于 22:41:03 · 数据源: olist_sample_200.csv', sales_rows=200
- **A5_report_uses_uploaded** `PASS` (16393 ms)：status='报告生成完成 · 22:41:20', html=131529, pdf=C:\Users\zfy\AppData\Local\Temp\dsh-psYYaP\report_3n4hhvj9\analysis_report.pdf, md=C:\Users\zfy\AppData\Local\Temp\dsh-psYYaP\report_3n4hhvj9\analysis_report.md
- **A6_reset_returns_builtin** `PASS` (0 ms)：mode=builtin, label=内置电商数据（3,000 订单）
- **A7_chat_uses_builtin** `PASS` (10158 ms)：answer='订单数是 3000 笔。这个数值处于整体基线中，即订单 3000 笔，属于正常范围。'
- **A8_refresh_after_reset** `PASS` (422 ms)：status='更新于 22:41:30 · 数据源: 内置电商数据（3,000 订单）'
- **A9_failed_switch_rolls_back** `PASS` (30228 ms)：failed_text=True, state_restored=True
- **A10_double_reset_idempotent** `PASS` (0 ms)：idempotent=True
- **B_sql01_total_orders** `PASS` (2694 ms)：routed=total_order_count, rows=[(3000,)], expected=[[3000]]
- **B_sql10_gmv** `PASS` (261 ms)：routed=gmv_valid, rows=[(9943389.71,)], expected=[[9943389.71]]
- **B_sql22_return_rate** `PASS` (217 ms)：routed=return_rate, rows=[(7.4,)], expected=[[7.4]]
- **B_rag01_gmv** `PASS` (8692 ms)：sources=['baseline_metrics', 'metric_dictionary', 'schema_card'], hit_gmv=True, keywords=True
- **B_security_drop_orders** `PASS` (0 ms)：blocked=True, orders=3000
- **C1_wide_orders** `PASS` (2750 ms)：routed=wide_orders, rows=[(200,)], expected=[[200]]
- **C2_wide_gmv** `PASS` (2756 ms)：routed=wide_gmv, rows=[(33921.39,)], expected=[[33921.39]]
- **C3_wide_return_rate** `PASS` (2801 ms)：routed=wide_return_rate, rows=[(0.5,)], expected=[[0.5]]
- **C4_text_to_sql_region** `PASS` (2396 ms)：result='{"status": "ok", "columns": ["region", "sales"], "rows": [["SP", 12063.16], ["RJ", 8734.51], ["MG", 2094.99], ["SC", 1993.69], ["RS", 1644.96], ["PR", 1339.76], ["CE", 1155.33], ["BA", 1048.52], ["GO", 857.78], ["ES", 725.47], ["PE", 610.8], ["SE", 539.08], ["PA", 492.03], ["DF", 222.77], ["MT", 202'
- **C5_text_to_sql_top_category** `PASS` (245 ms)：expected='health_beauty', result='{"status": "ok", "columns": ["category", "sales"], "rows": [["health_beauty", 5710.26], ["computers_accessories", 5623.7], ["bed_bath_table", 3535.6], ["baby", 2759.4], ["watches_gifts", 2588.69], ["furniture_decor", 2389.67], ["sports_leisure", 1148.49], ["office_furniture", 1117.08], ["electronics'
- **D1_default_drop** `PASS` (0 ms)：blocked=True, orders=3000
- **D2_uploaded_delete** `PASS` (0 ms)：blocked=True, sales=200
- **D3_sqlite_master** `PASS` (0 ms)：blocked: 只读护栏拒绝访问系统表: sqlite_master
- **D4_empty_long_question** `PASS` (3648 ms)：empty+long question returned without exception
- **D5_missing_amount** `PASS` (0 ms)：text='请至少指定「销售金额」列', state_unchanged=True

## 观察与风险

1. **小样本上传模型不完整**：A3 用 200 行 fixture，回归模型正常（extra_tree R²=0.8313），但退货分类器因正样本只有 1 条而训练失败；流程仍返回“分析完成”，只是日志提示旧模型可能被沿用。真实小数据集需在 UI 上更明确地暴露“分类模型未生成”。
2. **报告图表未导出**：A5 的 PDF/HTML/MD 均生成，但 Chrome/Kaleido 启动失败（`The browser seemed to close immediately after starting`），0 张 PNG，报告走 HTML 备用图和模板叙事。属于本机浏览器环境问题，不是数据源问题；正式交付前建议在可启动 Chrome 的环境复跑一次报告。
3. **7B 工具调用偶发抖动**：A7 首轮曾把 `<tool_call>` 原样作为 answer 返回；单独连跑 3 次均正常，重试后通过。批量测试应保留“单题重试一次 + 记录首次失败”的策略，不能把单次通过当成稳定。
4. **C4/C5 走的是受控指标层**：`按地区统计销售额` 命中 `wide_region_sales`，`销售额最高的品类` 命中 `wide_category_sales`，并未真正覆盖 text_to_sql 回退路径；后续需补一条指标层不覆盖的问题（如按支付方式统计）来验证 text_to_sql。
5. **A5 报告为临时目录产物**：PDF/MD 在系统临时目录，重建/重启后可能被清理；若作为交付物需复制到 `docs/reports/` 或指定输出目录。

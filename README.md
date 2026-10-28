# Task 02 AI Analytics Agent

实习任务二的独立代码工作副本。

## 来源

- 原始项目：`E:\learning_material\商务智能\实习\AI智能模块`
- 复制日期：2026-10-21
- 用途：在不妨碍原项目的前提下，为任务二增加 Text-to-SQL、RAG、评测和安全护栏。

## 当前状态

- 已复制现有可运行代码、配置、模型数据和项目文档。
- 原始默认模型和预处理数据保存在 `baseline_data/`。
- 上传新 CSV 后生成的数据保存在 `dynamic_data/`。
- 已保留原项目的 6 个 Gradio 标签页和 4 个 Agent 工具。
- 尚未加入任务二的 SQL、RAG 或评测功能。
- Git 仓库中的第一个提交代表改造前基线。

## 运行

在 Windows 中双击 `启动.bat`，然后打开：

```text
http://127.0.0.1:7862
```

当前依赖安装在系统 Python 3.13 中。更换电脑后需要按 `requirements.txt` 重建环境。

## 知识上下文

Text-to-SQL 数据库上下文位于：

```text
knowledge/schema_card.md
```

该文档汇总任务一五张表的粒度、主键、外键、历史快照、连接风险和指标口径。

当前只提供结构化知识，尚未接入 Agent 查询流程。

## SQL 安全护栏

只读 SQLite 执行模块：

```text
sql_rag/sql_guard.py
```

当前能力：

- 使用 SQLite `mode=ro` 只读连接。
- 设置 `PRAGMA query_only = ON`。
- 使用 SQLite Authorizer 拒绝写操作和危险数据库操作。
- 只允许单条 `SELECT` 或只读 `WITH`。
- 限制返回行数。
- 设置执行超时。
- 通过 `sql_rag/query_tool.py` 的 `run_approved_sql()` 返回统一结构。
- 通过 `sql_rag/text_to_sql.py` 构造受控 SQL 生成 Prompt。
- 通过 `parse_sql_candidate()` 解析 SQL、Markdown 围栏和 `UNANSWERABLE` 输出。
- 通过 `sql_rag/orchestrator.py` 串联问题、Prompt、模型、解析和只读查询。
- 通过 `sql_rag/ollama_model.py` 将本地 `qwen2.5:7b` 包装成可注入模型函数。
- 通过 `sql_rag/agent_tool.py` 创建 LangChain `query_ecommerce_database` 工具。

运行测试：

```powershell
python -m unittest discover -s tests -v
```

## Text-to-SQL 评测

10 条问题的基线评测：

```powershell
python evaluation/run_eval.py
```

评测问题：

```text
evaluation/questions.json
```

最新结果：

```text
evaluation/baseline_results.json
```

当前基线为 10 题通过 4 题。主要失败模式是模型错误判断 Schema 缺少字段，
以及把“有效订单状态”误解成“表中只有这些状态”。

紧凑 Schema 对照实验：

```text
knowledge/schema_card_compact.md
evaluation/compact_schema_results.json
```

同一套 10 题使用紧凑 Schema 仅通过 2 题，低于完整 Schema 的 4 题。
因此当前不采用紧凑版本作为默认 Text-to-SQL 上下文。

JSON Schema + 3 个 Few-shot 示例：

```text
knowledge/schema_context.json
evaluation/json_fewshot_results.json
```

同一套 10 题通过 5 题，当前最好，但仍未达到可接入 Agent 的稳定标准。

增加定向 Few-shot 后：

```text
开发集 10 题：10/10
未见验证集 5 题：3/5
```

开发集提升明显，但验证集仍只有 60%，说明定向示例存在过拟合风险。
当前 JSON Schema + Few-shot 仍作为最佳候选，而不是无条件采用。

两阶段表选择实验：

```text
sql_rag/two_stage.py
evaluation/two_stage_dev_results.json
evaluation/two_stage_validation_results.json
```

结果仍为开发集 10/10、验证集 3/5，没有净提升，并且每题需要两次模型调用。
因此两阶段模式保留为实验能力，不作为默认执行路径。

语义指标层：

```text
knowledge/metrics.json
sql_rag/metrics.py
evaluation/metric_layer_dev_results.json
evaluation/metric_layer_validation_results.json
evaluation/metric_layer_holdout_results.json
```

结果：

```text
开发集：10/10
第一版验证集：5/5
同义改写留出集：0/5
```

受控 SQL 能稳定执行已登记指标，但当前关键词匹配无法泛化到未见表达。

LLM 指标路由器：

```text
sql_rag/metric_router.py
evaluation/metric_router_dev_results.json
evaluation/metric_router_validation_results.json
evaluation/metric_router_holdout_results.json
```

结果：

```text
开发集：10/10
第一版验证集：5/5
同义改写留出集：4/5
```

模型只负责选择 `metric_id`，SQL 仍由受控模板生成。唯一失败是“订单最多的渠道”
被路由到完整渠道分布指标，说明需要独立的 Top-1 指标，而不是自由生成 SQL。

派生指标扩充后，注册表增加：

```text
top_order_channel
top_customer_channel
top_sales_category
top_refund_category
```

第二组留出题与回归结果：

```text
开发集：10/10
第一版验证集：5/5
第一版留出集：5/5
第二版留出集：5/5
```

第二版留出题虽然没有提前用于路由调优，但与派生指标在同一阶段设计，
因此仍不能替代后续完全独立的验收集。

Agent Tool 指标优先集成验证：

```text
evaluation/agent_tool_integration_results.json
```

已登记问题返回 `source = metric_layer`；未登记的平均标价问题成功回退为
`source = text_to_sql`，两种路径都保留 SQL Guard。

正式注册到 `tools.ALL_TOOLS` 后，真实 Agent 已能调用
`query_ecommerce_database`，并把原始自然语言问题作为 `question` 参数传入。

注册冒烟证据：

```text
evaluation/agent_registration_smoke.json
```

发现残留风险：最终回答会把工具返回的 `organic` 翻译成“有机搜索”。
后续需要增加结果表达护栏，禁止改写工具返回的枚举值。

结果表达护栏已加入：

```text
sql_rag/response_guard.py
evaluation/agent_response_guard_smoke.json
```

同一问题的最终回答已由“有机搜索”修正为：

```text
订单量最高的下单渠道是“organic”，订单数为999单。
```

## RAG 检索

当前使用中文友好的字符 n-gram TF-IDF 建立内存向量索引：

```text
sql_rag/knowledge_base.py
knowledge/task01_metric_dictionary.md
knowledge/task01_analysis_report.md
knowledge/data_limitations.md
```

RAG 检索评测：

```powershell
python evaluation/run_rag_eval.py
```

10 条问题的 Top-3 检索命中率：

```text
10 / 10 = 100%
```

注意：这只表示正确来源进入了前 3 个片段，不代表最终回答完全正确。

RAG Agent Tool：

```text
search_metric_knowledge
evaluation/agent_rag_smoke.json
```

真实 Agent 已验证会调用该 Tool 回答 GMV 口径，并引用：

```text
metric_dictionary / 1. 收入指标 / GMV
metric_dictionary / 7. 指标使用规则
schema_card / 7. 指标口径 / 7.1 GMV
```

## 版本控制

- 大型测试数据、模型文件、日志和缓存不进入 Git。
- 这些文件仍保留在当前工作目录中，因此可以正常运行。
- 后续每个功能应使用独立的小提交，便于查看差异和回退。


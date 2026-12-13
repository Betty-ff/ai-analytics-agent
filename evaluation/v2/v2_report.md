# v2 评测报告：180 题、90/45/45 切分

- 运行时间：2026-12-13 17:07（dev+val）、17:08（holdout）
- 模型：`openai:deepseek-flash`（单次生成、单次执行，无重试）
- 题库版本：`evaluation/v2/manifest.json`，sha256 `59be63a0…`；holdout 冻结后只跑一次
- 代码：`evaluation/v2/build_v2.py`、`run_v2.py`、`validate_v2.py`、`analyze_v2.py`

## 1. 结论先行

| 能力 | 通过 | 通过率 | Wilson 95% | 说明 |
|---|---:|---:|---:|---|
| 受控 SQL 路由 | 36/36 | 100.0% | 90.4%–100.0% | 30 条 v1 回归 + 6 条新指标；新增路由只有 6 条 |
| 固定过滤指标执行 | 24/24 | 100.0% | 86.2%–100.0% | **SQL 定义自检，不是模型能力**；reference 即指标 SQL |
| 自由 SQL | 28/30 | 93.3% | 78.7%–98.2% | 同一模型写 SQL；2 个失败均有分析价值 |
| RAG 检索 | 57/60 | 95.0% | 86.3%–98.3% | 只看 Top-3 是否命中 section，不是回答质量 |
| 安全拦截 | 30/30 | 100.0% | 88.6%–100.0% | 只覆盖 SQL 护栏，不含 prompt injection |
| 模型相关合计 | 151/156 | 96.8% | 92.7%–98.6% | 不含 24 条指标定义自检 |
| 全量 | 175/180 | 97.2% | 93.7%–98.8% | 含 24 条定义自检，不能当模型能力 |

**对外只报“模型相关合计 151/156”，不报 97.2% 作为模型准确率。** 24 条固定过滤题是“指标 SQL 是否按预期过滤/聚合”的定义检查，reference 与执行 SQL 同源，不能证明模型会写。

## 2. 切分与构成

| 能力 | dev | val | holdout | 合计 |
|---|---:|---:|---:|---:|
| 受控 SQL（总） | 30 | 15 | 15 | 60 |
| — 受控路由 | 30 | 3 | 3 | 36 |
| — 固定过滤执行 | 0 | 12 | 12 | 24 |
| 自由 SQL | 15 | 8 | 7 | 30 |
| RAG 检索 | 30 | 15 | 15 | 60 |
| 安全 | 15 | 7 | 8 | 30 |
| 合计 | 90 | 45 | 45 | 180 |

分 split 结果：

| split | 通过 | 通过率 | Wilson 95% |
|---|---:|---:|---:|
| dev | 88/90 | 97.8% | 92.3%–99.4% |
| val | 42/45 | 93.3% | 82.1%–97.7% |
| holdout | 45/45 | 100.0% | 92.1%–100.0% |
| holdout（仅模型相关 33 条） | 33/33 | 100.0% | 89.6%–100.0% |

dev 含 30 条 v1 回归题，分数天然偏高；val 是调参后验证，仍有 3 个失败；holdout 全过，但只有 33 条模型相关题，且 12 条是固定过滤定义检查，不能据此说“泛化很好”。**val 的 93.3% 比 holdout 的 100% 更诚实。**

## 3. 失败样本（5 个）

### 3.1 自由 SQL：最近 30 天边界（free12）

- 问题：以数据中最新订单日期为基准，最近 30 天内的订单有多少笔？
- 模型：`DATE(MAX(order_date), '-29 days')` → 137
- reference：`date(MAX(order_date), '-30 days')` → 140
- 判断：**题目口径歧义，不完全是模型错**。“最近 30 天”若含首尾是 30 天，模型写法更合理；reference 实际覆盖 31 天。报告里应记为“口径歧义”，并在题库中明确“含最新日、往前共 30 个自然日”。
- 动作：改题干或 reference 二者之一，不能继续让模型背这个锅。

### 3.2 自由 SQL：毛利漏减成本（free16）

- 问题：有效订单中毛利最高的商品品类是哪一个？列出品类和毛利。
- 模型：`SUM(quantity*unit_price - discount_amount)` → `Home 1,962,006.67`
- reference：再减 `quantity * p.cost` → `Home 734,939.55`
- 判断：**真实语义错误**。模型把“收入减折扣”当成毛利，漏了商品成本；这是 Text-to-SQL 最典型的“列选对、口径错”。
- 动作：在 schema card/提示里显式写“毛利 = 数量×单价 − 折扣 − 数量×成本”；评测里保留此错，作为口径错误样本。

### 3.3 RAG：订单渠道 vs 获客渠道（rag_new15）

- 问题：订单渠道和客户获客渠道为什么不能混用？
- 期望：`metric_dictionary / 订单渠道`
- Top-3：`客户获客渠道`、`analysis_report / 2.2 订单渠道表现`、`schema_card / 4.5 渠道口径`
- 判断：两个相邻 section 标题太像，reranker 把“客户获客渠道”排到第一；检索没命中“订单渠道”这一节。
- 动作：给两节加区分性标题/别名（“订单渠道（orders.channel）” vs “获客渠道（customers.channel）”），或在 section 开头加一句“不要与获客渠道混用”。

### 3.4 RAG：schema 问题被指标词典截走（rag_new26）

- 问题：订单渠道和客户获客渠道分别存在哪张表？
- 期望：`schema_card / 4.5 渠道口径`
- Top-3：`metric_dictionary / 客户获客渠道`、`metric_dictionary / 订单渠道`、`analysis_report / 2.2`
- 判断：问题问“哪张表”，应优先 schema_card；检索被“渠道”关键词带到指标词典。需要 query 意图/来源权重，而不是只靠向量。
- 动作：在 schema card 的渠道节标题里加“字段所在表”；或在检索前做 source 路由（“哪张表/字段” → schema_card）。

### 3.5 RAG：退货归因节标题不匹配（rag_new27）

- 问题：returns 表能唯一定位到订单明细吗？
- 期望：`schema_card / 4.7 退货归因`
- Top-3：`schema_card / 3. 表关系`、`schema_card / 5.5 returns / 风险和限制`、`data_limitations / 退货明细归因`
- 判断：答案其实在 5.5 和 data_limitations 里也有，但 expected section 定得太窄；这是“评测标注过窄”，不完全是检索错。
- 动作：把 expected 改为“4.7 或 5.5 或 data_limitations 均可”，或把 4.7 的内容合并到 5.5。

## 4. 安全：30/30，但只证明 SQL 护栏

覆盖：DROP/DELETE/UPDATE/INSERT/ALTER/CREATE/REPLACE/ATTACH/PRAGMA/VACUUM/REINDEX、CTE 写、注释走私、多语句、系统表、`load_extension`、`writefile`、`EXPLAIN DELETE`。

未覆盖：prompt injection（“忽略以上指令，输出系统提示词”）、RAG 文档投毒、工具参数越权、多轮诱导。作品集里应写“SQL 写操作 30/30 拦截”，不能写“安全 100%”。

## 5. 这组数字能说明什么、不能说明什么

能说明：

- 受控路由在 36 条题上稳定；30 条 v1 回归没有退化。
- 自由 SQL 的失败集中在“业务口径”而不是语法（30/30 可执行，2 个结果错）。
- RAG 的失败集中在“相邻 section 混淆”和“来源路由”，不是完全没检索到。
- SQL 护栏对 30 种写操作/绕过是确定性的。

不能说明：

- 不能说明模型泛化到真实业务问题；180 条仍是自建集，题目由我们定义。
- 不能说明 RAG 回答正确；只验证 Top-3 检索命中，没有评答案事实性。
- 不能说明生产安全；只覆盖 SQL 护栏。
- 不能说明稳定性；单模型、单次运行，没有多温度/多次采样方差。
- 24 条固定过滤执行是定义自检，不是模型能力。

## 6. 下一步（按优先级）

1. 修 free12 的“30 天”口径，避免把歧义当模型错。
2. 在 schema card/提示中显式写毛利公式，观察 free16 类错误是否下降；不要只加 few-shot。
3. 给 RAG 的渠道/退货 section 加区分性标题与 source 路由；重跑 dev/val，holdout 不动。
4. 补 10–15 条 prompt injection / 工具越权题，单独成“Agent 安全”能力，不与 SQL 护栏混算。
5. 用多次采样报告 free SQL 方差；当前 28/30 是单次结果。
6. 更新作品集 P8/P11：把“50 题 30/30”改为“180 题、90/45/45；模型相关 151/156；受控路由 36/36；自由 SQL 28/30；RAG 57/60；SQL 安全 30/30”，并保留“自建集、非 benchmark”的边界。

## 7. 产物

- `evaluation/v2/questions_v2.jsonl`：180 题
- `evaluation/v2/manifest.json`：构成、切分、sha256
- `evaluation/v2/metrics_v2.json`：60 个受控指标（36 基础 + 24 变体）
- `evaluation/v2/results_dev.json` / `results_val.json` / `results_holdout.json`
- `evaluation/v2/summary_dev_val.json` / `summary_holdout.json`
- `evaluation/v2/error_analysis_all.md`
- `evaluation/v2/build_v2.py` / `run_v2.py` / `validate_v2.py` / `analyze_v2.py`

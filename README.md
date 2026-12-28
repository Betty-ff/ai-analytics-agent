# Task 02 AI Analytics Agent

电商数据智能分析平台。实习任务二的独立代码工作副本，在任务一电商数据的基础上，
把数据分析做成了一个可对话、可评测、安全受控的 AI Agent。

## 关于 API Key 与外部模型服务

**本仓库不包含任何 API Key**，也没有可用的账号凭据。所有模型调用都在运行时读取环境变量，
密钥只放在本地 `.env`（已被 `.gitignore` 排除），仓库里的 `.env.example` 只有占位符。

当前版本默认**外接模型服务**，两个选项：

- **云端 OpenAI 兼容 API（`.env.example` 的默认配置）**：`LLM_PROVIDER=openai`，填写

  ```ini
  OPENAI_API_KEY=你的密钥
  OPENAI_BASE_URL=https://api.deepseek.com   # 也可换成通义 / 硅基流动等兼容端点
  OPENAI_MODEL=deepseek-flash
  ```

- **本地 Ollama（完全离线，无需任何密钥）**：`LLM_PROVIDER=ollama`，连接
  `http://localhost:11434`，对话模型 `qwen2.5:7b`、嵌入模型 `bge-m3`。

### 为什么当前选择外接 API

本机是普通开发机，没有可用的 GPU，7B 级模型在 CPU 上推理首字延迟高、并发差，
而在线的追问、SQL 生成、报告叙事都需要低延迟响应——本机跑内置模型会让交互体验明显变慢。
项目要验证的是「问数 → 分析 → 报告」整条业务链路，所以把模型推理放在外部服务商，
本机只承担数据处理、指标计算与前端渲染。这也是当前 Demo 能以接近真实产品的响应速度跑起来的原因。

**后续计划**：租用带 GPU 的服务器，用 vLLM / Ollama 部署内置模型，
把 `.env` 里的 `OPENAI_BASE_URL` 指向自建服务、`LLM_PROVIDER` 保持 `openai` 即可切换，
业务代码不需要改动——相当于把「外接 API」换成「自建 API」。

代码中没有任何硬编码密钥。不配置模型服务也能启动并浏览界面与固定指标问数；
依赖 LLM 的环节（LLM 意图路由、Text-to-SQL 生成、报告点评）会明确提示「模型调用失败」，
不会静默返回编造结果。

## 界面预览

| 经营总览 | 智能对话 |
|---|---|
| ![经营总览](<docs/screenshots/01-经营总览.png>) | ![智能对话](<docs/screenshots/06-智能对话-实际问答.png>) |

| 数据导入与字段映射 | 报告中心 |
|---|---|
| ![数据导入](<docs/screenshots/02-数据导入.png>) | ![报告中心](<docs/screenshots/04-报告中心.png>) |

## 项目定位

面向电商业务数据的「智能问数 + 分析 Agent」，核心能力：

- **自然语言问数**：中文问题 → 受控指标 / 组合引擎 / 只读 Text-to-SQL 三层路由。
- **指标语义层**：固定口径指标 + 「度量 × 维度 × 聚合」组合引擎，SQL 由白名单拼接，模型不直接写 SQL。
- **RAG 知识检索**：指标口径、Schema 说明、分析报告、数据限制的混合检索（TF-IDF + 向量 + LLM 重排）。
- **机器学习**：销售预测、退货预测、RFM 客户分群；「数据导入」上传数据后自动对比多个模型、输出最优模型与特征洞察。
- **多模态（实验脚本）**：`analytics/multimodal_module.py` 提供图片跨模态分析演示，未接入主界面。
- **安全护栏**：只读 SQL 执行 + 结果表达护栏，防止越权写库和改写枚举值。
- **评测体系**：180 题 v2 评测集（90/45/45 切分，覆盖受控 SQL / 自由 SQL / RAG / 安全四类能力）+ 早期小规模基线，含留出集 / 盲测防过拟合。

## 功能总览

### 前端页面与后端接口（React + FastAPI）

Phase 3 已完成前后端分离：前端为独立 **React 18 + TypeScript + Vite** SPA（本地打包 ECharts，构建产物位于 `frontend/dist/`），由 **FastAPI**（`app/main.py`）通过 `/api/v1/*` 提供 REST API 并同端口托管前端静态资源。

| 页面 | 功能 |
|---|---|
| 经营总览 | 销售额趋势、品类占比、地区分析、RFM 分群、退货率、特征重要性、利润分析等 KPI 与 OLAP 切片看板 |
| 数据导入 | 上传 CSV → 字段映射预览 → 自动预处理与多模型对比（AutoML），支持多租户数据集隔离 |
| 智能对话 | 与「数智助手」Agent 自然语言对话，自动调用工具回答问题并保留多会话历史 |
| 报告中心 | 勾选章节生成 PDF / Markdown / HTML 分析报告，支持在线预览与下载 |
| 异步任务 | 查看后台耗时任务（如数据导入、报告生成）的进度、状态与取消操作 |
| 账户管理 | 登录 / 注册 / 个人资料、密码修改、会话吊销、用量与审计日志（含管理员用户管理接口） |

> 交互式 API 文档位于 `http://127.0.0.1:8000/docs`；
> 多模态分析保留为独立实验脚本（`app/analytics/multimodal_module.py`），不在主界面中展示。

### 8 个 Agent 工具

| 工具 | 职责 |
|---|---|
| `query_ecommerce_database` | 电商数据库问数：优先受控指标，未命中回退只读 Text-to-SQL |
| `search_metric_knowledge` | 检索指标口径、Schema、分析报告、数据限制，并返回来源 |
| `predict_sales` | 销售金额预测（LightGBM 回归） |
| `customer_segmentation` | RFM 客户分群（K-Means，高价值 / 潜力 / 一般 / 流失风险） |
| `return_prediction` | 退货预测与各品类退货率统计 |
| `diagnose_returns` | 退货诊断四步工作流：概览 → 对比 → 归因 → 建议 |
| `diagnose_gmv` | GMV 诊断四步工作流：概览 → 对比 → 归因 → 建议 |
| `feature_importance` | 销售预测模型的特征重要性排名 |

## 技术栈

| 层 | 技术 |
|---|---|
| Agent 编排 | LangChain（Agent + StructuredTool） |
| LLM | Ollama（`qwen2.5:7b` 默认）/ DeepSeek（OpenAI 兼容，`deepseek-flash`），`.env` 可切换 |
| 向量 / 嵌入 | `bge-m3`（Ollama），字符 n-gram TF-IDF |
| 视觉模型 | `llava:7b`（多模态实验脚本使用，未接入主界面） |
| 后端 API | FastAPI + Uvicorn（`app/main.py`，REST `/api/v1/*`） |
| 前端 | React 18 + TypeScript + Vite（本地打包 ECharts，`frontend/`） |
| 数据库与存储 | 业务查询 SQLite 只读连接（`seeds/ecommerce.db`）；元数据库默认 SQLite（`storage/meta/app_meta.db`），生产支持 **PostgreSQL + Alembic**；产物支持本地 `storage/` 与 **S3 兼容对象存储**（Docker Compose 默认 `rustfs/rustfs`） |
| 部署 | Docker / Docker Compose（`Dockerfile`、`docker-compose.yml`） |
| 机器学习 | LightGBM / XGBoost / K-Means |
| 语言 | Python 3.13 |

## 问数链路：三层路由

`query_ecommerce_database` 内部按顺序尝试，命中即返回：

1. **指标路由** `metric_router`：LLM 从 `knowledge/metrics.json` 选择 `metric_id`，执行受控 SQL 模板。
   LLM 返回 `UNSUPPORTED` 时用 `select_metric` 关键词确定性匹配兜底（带时间 / 数值区间等
   额外筛选的问题不兜底，交给下游）。
2. **组合引擎** `semantic_layer`：LLM 把问题拆解为「度量 × 维度 × 聚合」，白名单校验后拼 SQL。
   由 `knowledge/measures.json`（16 度量）+ `knowledge/dimensions.json`（8 维度）组合，
   覆盖约 104 种问法；派生指标（客单价 / 退货率 / 退款率 / 复购）不参与自由组合。
3. **只读 Text-to-SQL** `text_to_sql`：受控 Prompt 生成单条只读 SQL，作为兜底回退。

三层共享同一道只读 SQL 护栏，保证任何路径都不会产生写操作。

## SQL 安全护栏

只读 SQLite 执行模块 `sql_rag/sql_guard.py`：

- SQLite `mode=ro` 只读连接 + `PRAGMA query_only = ON`。
- SQLite Authorizer 拒绝写操作和危险数据库操作。
- 只允许单条 `SELECT` 或只读 `WITH`。
- 限制返回行数，设置执行超时。
- 通过 `sql_rag/query_tool.py` 的 `run_approved_sql()` 返回统一结构。

结果表达护栏 `sql_rag/response_guard.py`：最终回答必须基于工具返回的精确值，禁止改写枚举值
（如把 `organic` 翻译成「有机搜索」）、禁止编造出处。

## RAG 知识检索

中文友好的混合检索 `sql_rag/knowledge_base.py`：

- 字符 n-gram TF-IDF + `bge-m3` 向量（`RETRIEVAL_STRATEGY=hybrid`）。
- LLM 重排 `sql_rag/llm_reranker.py`。
- 证据校验 `sql_rag/evidence_verifier.py`，回答必须能被检索到的证据支持。

知识源（`knowledge/`）：

```text
schema_card.md               Schema 卡片（表结构 / 粒度 / 口径 / 风险）
schema_context.json          JSON Schema + Few-shot 上下文
metrics.json                 受控指标注册表（含派生指标）
metric_aliases.json          指标别名（用于定义类问题路由）
measures.json / dimensions.json  组合引擎的度量与维度
task01_metric_dictionary.md  指标字典
task01_analysis_report.md    任务一分析报告
data_limitations.md          数据限制与已知风险
baseline_metrics.md          关键基线参照系（解读时判断异常）
```

## 评测体系

### v2 全量评测集（180 题）

`evaluation/v2/` 是当前主评测集：**180 题**，按「能力 × 切分」组织，题库用 sha256 冻结（`evaluation/v2/manifest.json`），holdout 只跑一次。

| 能力 | dev | val | holdout | 合计 |
|---|---:|---:|---:|---:|
| 受控 SQL（指标路由 + 固定过滤执行） | 30 | 15 | 15 | 60 |
| 自由 Text-to-SQL | 15 | 8 | 7 | 30 |
| RAG 检索 | 30 | 15 | 15 | 60 |
| 安全拦截 | 15 | 7 | 8 | 30 |
| **合计** | **90** | **45** | **45** | **180** |

结果（`openai:deepseek-flash`，单次生成、单次执行、无重试）：

| 指标 | 数值 |
|---|---|
| 全量 | 175/180（97.2%，Wilson 95% 93.7%–98.8%） |
| 模型相关合计（剔除 24 条指标定义自检） | 151/156（96.8%） |
| dev / val / holdout | 88/90 · 42/45 · 45/45 |

> 受控 SQL 的 60 题里有 24 题是「指标 SQL 是否按预期过滤/聚合」的定义自检（reference 与执行 SQL 同源），
> 只能验证口径实现、不能证明模型会写 SQL，因此对外只报「模型相关合计 151/156」，不把 97.2% 当模型准确率。

复现方式：

```powershell
python evaluation/v2/run_v2.py --split dev,val
python evaluation/v2/run_v2.py --split holdout --workers 4
python evaluation/v2/analyze_v2.py --splits dev,val
```

结果与报告：`evaluation/v2/summary_dev_val.json`、`summary_holdout.json`、`v2_report.md`、`error_analysis.md`。

### 早期小规模基线（历史）

```powershell
python evaluation/scripts/run_eval.py                    # 单层 Text-to-SQL 基线（历史）
python evaluation/scripts/run_metric_router_baseline.py  # 指标路由基线（当前，含关键词兜底）
```

- 单层 Text-to-SQL 基线（历史）：10 题通过 4 题，主要失败是模型把「有效订单状态」误解成
  「表中只有这些状态」而过度拒答（`unanswerable`）。
- 指标路由基线（当前）：**10 题通过 10 题**，每题由受控指标精确接住，不再依赖自由 Text-to-SQL。
  结果见 `evaluation/results/metric_router_baseline_results.json`。

### RAG 检索评测（历史小规模，10 题）

```powershell
python evaluation/scripts/run_rag_eval.py
```

10 条问题 Top-3 检索命中率 10/10（100%）。注意这只表示正确来源进入了前 3 个片段，
不代表最终回答完全正确，回答质量还受生成与表达护栏约束。

### 留出集 / 盲测

评测严格区分开发集、验证集、留出集，并用盲测（`run_seventh_blind_eval.py`、
`run_eighth_blind_eval.py`）防止示例过拟合。新增评测问题与调优必须回归现有集合并确认无退化。

## 目录结构

按「业务能力 → 代码职责」分层：业务源码集中在 `app/`，独立前端在 `frontend/`，
证据与运维落在 `evaluation / tests / scripts / alembic / docs`。

```text
app/
  main.py                     FastAPI 入口（lifespan、探针、静态托管 frontend/dist）
  config.py                   全局配置（路径 / LLM / 检索 / AutoML / 安全）
  api/                        REST 路由（auth / datasets / overview / chat / reports / jobs / account）
  services/                   业务服务层（chat / dataset / job / overview / report）
  core/                       核心域（agent / tools / auth / meta_db / tenant_context / artifact_store / dataset_state / governed_data）
  analytics/                  分析能力（auto_pipeline / automl_module / overview_metrics / report_module / visualization_module / multimodal_module）
  ui/                         看板与图标工具（overview_dashboard / ui_icons）
  sql_rag/                    三层路由、只读 SQL 护栏、混合检索、证据校验
frontend/                     独立 React 18 + TypeScript + Vite 前端（本地 ECharts，构建至 dist/）
alembic/                      PostgreSQL 元数据库迁移脚本
knowledge/{builtin,olist}/    指标 / Schema / 口径知识源（按领域分区）
seeds/                        只读初始种子数据（ecommerce.db 与 default_artifacts/）
storage/                      运行态唯一可写根目录（meta/、workspaces/、dynamic/、tmp_uploads/、cache/、logs/）
evaluation/                   评测脚本与报告（README.md、scripts/ 及留出保护区）
tests/                        单元测试与 fixtures/
scripts/                      启动.bat、关闭.bat、Olist 数据准备、备份恢复、PG 迁移、环境与卫生检查
docs/                         内部文档与 screenshots/（本地保留，不入库）
```


## 快速开始

```powershell
# 1. 克隆仓库
git clone https://github.com/<your-name>/<repo-name>.git
cd <repo-name>

# 2. 创建虚拟环境并安装依赖（建议 Python 3.11+）
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 3. 配置模型：复制模板，填入你自己的密钥（仓库不附带任何 Key）
Copy-Item .env.example .env
# 编辑 .env 填 OPENAI_API_KEY；或直接用本地 vLLM / Ollama

# 4. 启动 FastAPI 后端（若已构建 frontend/dist 则同端口托管 SPA）
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

打开 <http://127.0.0.1:8000>（API 文档：<http://127.0.0.1:8000/docs>）。Windows 下也可以直接双击 `scripts/启动.bat`（停止请双击 `scripts/关闭.bat`）。

> `seeds/` 中的只读种子数据库与默认产物已随仓库提交，克隆后即可使用；
> 运行时元数据、多租户工作空间与上传动态产物统一收敛至 `storage/`。

## 环境配置

通过 `.env` 配置（模板见 `.env.example`），常用项：

| 变量 | 说明 |
|---|---|
| `LLM_PROVIDER` | `vllm`（本地 GPU 生产）/ `ollama`（本地开发）/ `openai`（外部兼容 API） |
| `VLLM_MODEL` / `OLLAMA_MODEL` / `OPENAI_MODEL` | 当前活跃模型名 |
| `EMBEDDING_PROVIDER` / `EMBEDDING_MODEL` | 向量嵌入提供方与模型（默认 `bge-m3`） |
| `ECOMMERCE_DB_PATH` | 内置电商数据库路径（默认 `seeds/ecommerce.db`） |
| `META_DB_URL` | 元数据库连接串（默认 SQLite `storage/meta/app_meta.db`，支持 PostgreSQL） |
| `STORAGE_BACKEND` | `local`（默认 `storage/workspaces/`）或 `s3`（MinIO/S3 对象存储） |
| `INTENT_ROUTER_MODE` | 意图路由模式（`manual` / `hybrid`） |
| `KNOWLEDGE_ROUTER_MODE` | 知识路由模式（`llm` / `manual` / `hybrid`） |
| `RETRIEVAL_STRATEGY` | 检索策略（`tfidf` / `hybrid`） |

## 版本控制

- 不进入 Git：`.env`（API Key）、`__pycache__/`、`.venv/`、日志、`.tmp/`、
  运行态根目录 `storage/`、`dynamic_data/`、`report_*/`、大型测试素材 `test_data/`。
- `seeds/`（`ecommerce.db` 与 `default_artifacts/`）与 `tests/fixtures/test_images/` 随仓库保存以保证克隆即用。
- 每个功能使用独立的小提交，便于查看差异和回退。

## 许可证

本项目采用 [MIT License](LICENSE) 开源。

---

如果这个项目对你有帮助，欢迎 Star ⭐


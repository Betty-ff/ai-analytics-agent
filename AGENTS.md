---
description: 本项目跨阶段规划、重构与 /teamwork 交接时的强制架构与目录规范检查清单
---

# 项目工程与规划护栏（task02-ai-analytics-agent）

1. **跨阶段规划与 `/teamwork` 交接完整性**
   每次制定后续阶段计划或向子智能体/`/teamwork` 交接任务时，**必须逐项显式核对并带上以下已确认决策**，禁止只传功能需求摘要：
   - **前端路线**：Phase 1–2 保持 Gradio + 鉴权层；FastAPI 后端与独立 React/Vue 前端在 Phase 3（`M3.1`）抽离。
   - **存储与元数据库**：运行时唯一可写根目录为 `storage/`（`storage/meta/app_meta.db`、`storage/workspaces/`、`storage/dynamic/`、`storage/logs/`）；PostgreSQL 与对象存储留待 Phase 3。
   - **模型部署路径**：当前保留外部 OpenAI 兼容 API（`LLM_PROVIDER=openai`），Phase 2 做对照评测，Phase 3 切本地 GPU 部署（`Ollama` / `vLLM`）。
   - **第二压测基准**：公开 9 表 Olist 数据集（`schema_pack="olist"`）。
   - **渐进式目录分区边界**：明确写清本阶段推进哪些目录迁移（如 `knowledge/{builtin,olist}/`、清理/隔离旧 `dynamic_data/` 与 `baseline_data/`），以及哪些大动作留到 Phase 3 `M3.1`（`core/`、`analytics/`、`sql_rag/`、`ui/` 迁入 `app/`、拆分超大模块、迁入 `seeds/`），禁止遗漏或贸然在早期阶段大搬家。

2. **留出评测集红线**
   严禁读取、引用或针对 `evaluation/questions/`、`evaluation/v2/`、`evaluation/fixtures/`、`evaluation/results/`、`evaluation/runs/` 调参；只允许查阅 `evaluation/README.md` 与 `evaluation/scripts/`。

3. **安全与测试习惯**
   - 本项目 `.venv` 未安装 `pytest`，统一使用 `.\.venv\Scripts\python.exe -B -m unittest ...` 验证。
   - 所有多租户回调必须经 `AuthService.authenticate_token()` 验签（含 `token_version` 校验），不得信任前端裸 `workspace_id` / `user_id`。

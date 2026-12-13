# 评测体系

本目录把「题集 / 脚本 / 结果 / 整轮运行」分开存放，便于复现与对照。

```text
evaluation/
├── questions/   评测题集（开发集、验证集、留出集、盲测、RAG 挑战题）
├── scripts/     评测与出题脚本（run_* / build_* / inspect_* / smoke）
├── results/     历次评测结果 JSON（单次运行、基线、冒烟、对照快照）
├── runs/        整轮批量评测的运行记录（含日志与 summary）
├── v2/          v2 评测集与对照报告
└── fixtures/    评测用的小样本数据
```

## 常用命令

```powershell
# 指标路由基线（当前主评测，10 题）
python evaluation/scripts/run_metric_router_baseline.py

# 单层 Text-to-SQL 基线（历史对照）
python evaluation/scripts/run_eval.py

# RAG 检索评测
python evaluation/scripts/run_rag_eval.py

# 双轨评测（EX 客观比对 + LLM-as-a-Judge）
python evaluation/scripts/run_dual_track_eval.py

# 整轮宽表回归（数据源 test_data/olist_ecommerce_merged.csv）
python evaluation/scripts/run_wide_suite.py --source test_data/olist_ecommerce_merged.csv
```

## 约定

- 题集只增不改：新增题目进 `questions/`，历史结果留在 `results/` 作为对照，不覆盖。
- 区分开发集 / 验证集 / 留出集，盲测题（`*_blind*` / `*_holdout*`）不得用于调参。
- 脚本从仓库根目录运行，路径基于 `config.py` 的 `ROOT` 解析。
- 评测结果里出现新基线时，同步更新 `docs/report.md` 的对照表。

## 相关文档

- 评测报告：[`docs/report.md`](../docs/report.md)
- 测试方案：[`docs/整体测试大纲.md`](../docs/整体测试大纲.md)、[`docs/初步测试方案.md`](../docs/初步测试方案.md)
- 批量回归计划：[`docs/批量测试_今晚执行计划.md`](../docs/批量测试_今晚执行计划.md)

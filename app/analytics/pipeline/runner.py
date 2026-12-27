"""全流程自动化分析管道编排与结果汇总。"""
from __future__ import annotations

import os
import warnings

import pandas as pd

from app.analytics.pipeline.detector import detect_columns
from app.analytics.pipeline.patterns import CRITICAL_COLUMNS
from app.analytics.pipeline.preprocess import auto_preprocess
from app.analytics.pipeline.rfm import compute_rfm
from app.analytics.pipeline.trainer import train_automl_models

warnings.filterwarnings("ignore")

def run_full_pipeline(csv_path: str, output_dir: str = None,
                       time_budget: int = 60,
                       progress_callback=None,
                       *,
                       column_overrides: dict | None = None,
                       activate_wide: bool = True) -> dict:
    """
    上传 CSV → 全流程自动运行

    Args:
        csv_path: 上传的 CSV 文件路径
        output_dir: 输出目录（保存模型、清洗数据、分群结果）
        time_budget: AutoML 时间预算
        progress_callback: 可选，进度回调函数 (msg: str) -> None
        column_overrides: 可选，显式列名映射覆盖（替代线程不安全的猴子补丁）
        activate_wide: False 时仅在 output_dir 构建 current_wide.db，不污染全局 config

    Returns:
        dict: {detection, preprocessing, rfm, models, output_dir, cleaned_path}
    """
    if output_dir is None:
        from app import config
        output_dir = config.DYNAMIC_DATA_DIR

    os.makedirs(output_dir, exist_ok=True)

    def log(msg):
        print(msg)
        if progress_callback:
            progress_callback(msg)

    log("📂 读取 CSV 文件...")
    # 尝试多种编码
    for enc in ["utf-8", "gb18030", "gbk", "gb2312", "latin-1"]:
        try:
            df = pd.read_csv(csv_path, encoding=enc)
            log(f"  ✅ 使用编码: {enc}, {len(df)} 行 × {len(df.columns)} 列")
            break
        except (UnicodeDecodeError, UnicodeError):
            continue
    else:
        raise ValueError(f"无法读取 CSV 文件: {csv_path}")

    # Step 1: 列名检测
    log("🔍 自动识别列名...")
    column_map = detect_columns(df)
    if column_overrides:
        for role, col in column_overrides.items():
            if col is None or col in df.columns:
                column_map[role] = col

    # Step 2: 预处理
    log("🧹 数据预处理...")
    df_clean = auto_preprocess(df, column_map)

    # 保存清洗数据
    cleaned_path = os.path.join(output_dir, "预处理结果.csv")
    df_clean.to_csv(cleaned_path, index=False, encoding="utf-8-sig")
    log(f"  ✅ 清洗数据已保存: {cleaned_path}")

    # Step 3: RFM 分群
    log("👥 RFM 客户分群...")
    rfm_df = compute_rfm(df_clean, column_map)
    if not rfm_df.empty:
        rfm_path = os.path.join(output_dir, "customer_segments.csv")
        rfm_df.to_csv(rfm_path, index=False, encoding="utf-8-sig")
        log(f"  ✅ 分群结果已保存: {rfm_path} ({len(rfm_df)} 客户)")
    else:
        rfm_path = None
        missing = [name for name, key in (("客户ID", "customer_id"), ("订单日期", "order_date"),
                                          ("销售金额", "total_amount"))
                   if not column_map.get(key)]
        reason = f"缺少必要列（{', '.join(missing)}）" if missing else "数据不满足计算条件"
        rfm_reason = reason
        log(f"  ⚠️ 跳过 RFM 分群：{reason}")

    # Step 4: 模型训练
    log("🤖 AutoML 模型训练...")
    model_results = train_automl_models(df_clean, column_map, time_budget, output_dir)

    # Step 5: 保存列名映射（供后续参考）
    import json
    map_path = os.path.join(output_dir, "column_mapping.json")
    with open(map_path, "w", encoding="utf-8") as f:
        json.dump({k: v for k, v in column_map.items() if v is not None},
                   f, ensure_ascii=False, indent=2)

    # Step 6: 标准化成宽表 + 切换问数数据源（需求 A：换电商数据继续问数）
    wide_rows = 0
    wide_db_path = os.path.join(output_dir, "current_wide.db")
    try:
        if activate_wide:
            from app.sql_rag.data_standardizer import activate_wide_data_source
            std_df, _ = activate_wide_data_source(
                df, wide_db_path,
                column_map=column_map,
            )
        else:
            from app.sql_rag.data_standardizer import standardize_dataframe, build_wide_db
            std_df, _ = standardize_dataframe(df, column_map=column_map)
            build_wide_db(std_df, wide_db_path)
        wide_rows = len(std_df)
        log(f"  ✅ 问数宽表已就绪（{wide_rows} 行），可在「智能对话」自然语言问数")
    except Exception as exc:
        # 宽表问数是上传链路的一部分；失败必须让调用方回滚，不能静默跳过。
        log(f"  ❌ 宽表问数数据源不可用：{exc}")
        raise RuntimeError(f"宽表问数数据源不可用: {exc}") from exc

    log("\n✅ 全流程完成！")
    log(f"  输出目录: {output_dir}")
    if model_results.get("artifacts_warning"):
        log(f"  {model_results['artifacts_warning']}")

    return {
        "column_map": column_map,
        "cleaned_path": cleaned_path,
        "rfm_path": rfm_path,
        "rfm_rows": len(rfm_df) if not rfm_df.empty else 0,
        "rfm_reason": locals().get("rfm_reason"),
        "models": model_results,
        "artifacts_ok": model_results.get("artifacts_ok"),
        "artifacts_warning": model_results.get("artifacts_warning"),
        "output_dir": output_dir,
        "total_rows": len(df),
        "total_columns": len(df.columns),
        "wide_rows": wide_rows,
    }


def collect_model_warnings(results: dict) -> list[str]:
    """汇总模型训练环节的问题，供 UI 顶部醒目标注。

    返回人类可读的问题列表；空列表表示模型环节无异常。每条消息都已带完整
    中文语义，可直接拼进 Markdown。
    """
    problems: list[str] = []
    models = results.get("models") if isinstance(results, dict) else None
    if not isinstance(models, dict) or not models:
        # 没有任何模型训练记录，无需提示
        return problems

    reg = models.get("regression")
    if isinstance(reg, dict) and "error" in reg:
        problems.append(f"销售预测模型未生成：{reg.get('error')}")

    cls = models.get("classification")
    if isinstance(cls, dict):
        if "error" in cls:
            problems.append(f"退货预测模型未生成：{cls.get('error')}")
        elif cls.get("weak_model"):
            problems.append(
                "退货预测模型判别力不足（Recall=0 或 AUC≈0.5），"
                "不具备退货预警能力；请改用「品类退货率」等统计指标分析退货。"
            )
    else:
        # 没有 classification 键：退货列缺失或只有单一取值，模型被跳过
        problems.append(
            "退货预测模型未训练：数据缺少「退货标识」列，或退货列只有单一取值。"
        )

    return problems


def pipeline_summary(results: dict) -> str:
    """生成管道运行结果摘要（Markdown）"""
    problems = collect_model_warnings(results)
    if problems:
        lines = ["# ⚠️ 分析完成（部分模型异常）\n"]
        lines.append("> 以下模型环节存在问题，相关预测结果请勿直接用于业务判断：")
        for problem in problems:
            lines.append(f"> - {problem}")
        lines.append("")
    else:
        lines = ["# 🎉 自动分析完成\n"]

    lines.append("## 数据概况")
    lines.append(f"- 总行数: {results['total_rows']:,}")
    lines.append(f"- 总列数: {results['total_columns']}")
    lines.append(f"- 输出目录: `{results['output_dir']}`")

    # 列名映射
    cm = results.get("column_map", {})
    identified = {k: v for k, v in cm.items() if v is not None}
    if identified:
        lines.append(f"\n## 列名识别")
        lines.append(f"成功识别 **{len(identified)}** 个关键列")

    # RFM
    if results.get("rfm_path"):
        lines.append(f"\n## 客户分群")
        lines.append(f"共 **{results['rfm_rows']}** 位客户，分为 4 个群体")
    elif results.get("rfm_reason"):
        lines.append(f"\n## 客户分群")
        lines.append(f"⚠️ 已跳过：{results['rfm_reason']}。RFM 分群需要客户ID、订单日期、销售金额三者齐全。")

    # 模型
    models = results.get("models", {})
    if models:
        lines.append(f"\n## 模型训练")
        if "regression" in models:
            reg = models["regression"]
            if "error" not in reg:
                lines.append(f"### 📈 销售预测（回归）")
                lines.append(f"- 最优模型: **{reg.get('best_model', 'N/A')}**")
                lines.append(f"- R²: {reg.get('r2', 0):.4f}")
                lines.append(f"- RMSE: {reg.get('rmse', 0):.2f}")
                lines.append(f"- 特征数: {reg.get('features', 0)}")
                lines.append(f"- 训练耗时: {reg.get('training_time', 0):.1f}s")
            else:
                lines.append(f"### 📈 销售预测: ❌ {reg['error']}")

        if "classification" in models:
            cls = models["classification"]
            if "error" not in cls:
                lines.append(f"### 📦 退货预测（分类）")
                lines.append(f"- 最优模型: **{cls.get('best_model', 'N/A')}**")
                lines.append(f"- Accuracy: {cls.get('accuracy', 0):.4f}（正样本仅占 {cls.get('positive_rate', 0):.1%}，此项易被误读）")
                lines.append(f"- AUC: {cls.get('auc', 0):.4f}")
                lines.append(f"- Recall（抓到多少退货单）: {cls.get('recall', 0):.4f}")
                lines.append(f"- Precision（报出来的准不准）: {cls.get('precision', 0):.4f}")
                cm = cls.get("confusion_matrix")
                if cm:
                    lines.append(f"- 混淆矩阵: TP={cm['tp']} FP={cm['fp']} FN={cm['fn']} TN={cm['tn']}")
                lines.append(f"- 特征数: {cls.get('features', 0)}")
                lines.append(f"- 训练耗时: {cls.get('training_time', 0):.1f}s")
                if cls.get("warning"):
                    lines.append(f"\n> {cls['warning']}")
            else:
                lines.append(f"### 📦 退货预测: ❌ {cls['error']}")
                if cls.get("hint"):
                    lines.append(f"   建议: {cls['hint']}")

    lines.append(f"\n> 💡 现在可以切换到「智能对话」「报告中心」使用新数据")

    return "\n".join(lines)

"""AutoML 回归/分类模型训练与并发互斥锁。"""
from __future__ import annotations

import os
import warnings

import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import LabelEncoder

from app.analytics.pipeline.patterns import _SkipModelTraining, normalize_return_series
from app.analytics.pipeline.preprocess import profit_is_available

warnings.filterwarnings("ignore")

_AUTOML_FIT_LOCK = None


def _get_automl_fit_lock():
    import threading
    global _AUTOML_FIT_LOCK
    if _AUTOML_FIT_LOCK is None:
        _AUTOML_FIT_LOCK = threading.Lock()
    return _AUTOML_FIT_LOCK


def train_automl_models(df: pd.DataFrame, column_map: dict,
                         time_budget: int = 60,
                         output_dir: str = None) -> dict:
    """
    使用 FLAML 自动训练回归 + 分类模型

    Args:
        df: 预处理后的 DataFrame
        column_map: 列名映射
        time_budget: AutoML 时间预算（秒）
        output_dir: 输出目录

    Returns:
        dict: 训练结果摘要
    """
    import joblib
    from flaml import AutoML
    from sklearn.metrics import r2_score, mean_squared_error, mean_absolute_error
    from sklearn.metrics import accuracy_score, roc_auc_score, recall_score, precision_score, confusion_matrix

    if output_dir is None:
        from app import config
        output_dir = config.DYNAMIC_DATA_DIR
    os.makedirs(output_dir, exist_ok=True)

    results = {}

    # 训练前先清掉上一次的模型文件。
    # 否则一旦这次训练失败，磁盘上残留的旧 .pkl 会被当成新数据的模型继续使用，
    # 用户看到的预测结果其实来自另一份数据 —— 这是最危险的一种"看起来一切正常"。
    for stale in ("sales_predictor.pkl", "return_predictor.pkl", "feature_names.pkl"):
        stale_path = os.path.join(output_dir, stale)
        if os.path.exists(stale_path):
            try:
                os.remove(stale_path)
                print(f"  🧹 已清理旧模型: {stale}")
            except OSError:
                pass

    # 确定要排除的非特征列
    exclude_cols = set()
    for role, col in column_map.items():
        if col and role in ("order_id", "customer_id", "product_id", "order_date"):
            exclude_cols.add(col)
    exclude_cols.add("_order_date_parsed")

    # ── 防止数据泄漏 ──
    # 回归要预测的是「销售金额」，而利润是金额减去成本得来的。
    # 把利润当特征等于把答案的一部分喂给模型，R² 会虚高到没意义。
    # 注意：这里的利润可能是 ETL 里新建的 profit_margin，也可能是原始数据自带的列
    #      （比如 Superstore 的 Profit），两个都得排除。
    # 清洗阶段会把不可用的利润列填成中位数，如果让它进特征就是在预测常数。
    # 这里统一剔除「几乎全是同一个值」的列。
    near_constant = {
        c for c in df.columns
        if df[c].dtype in ("int64", "float64", "int32", "float32")
        and df[c].notna().any()
        and df[c].nunique(dropna=True) <= 1
    }
    if near_constant:
        print(f"  ℹ️ 剔除常数列: {sorted(near_constant)}")

    leaky_cols = {"profit_margin"} | near_constant
    profit_src_col = column_map.get("profit_margin")
    if profit_src_col:
        leaky_cols.add(profit_src_col)

    # ── 回归任务：销售金额预测 ──
    amount_col = column_map.get("total_amount")
    if amount_col and amount_col in df.columns:
        print(f"🔧 训练回归模型（目标: {amount_col}）...")
        try:
            # 准备特征
            feature_cols = []
            for c in df.columns:
                if c in exclude_cols or c == amount_col or c in leaky_cols:
                    continue
                if df[c].dtype in ("int64", "float64", "int32", "float32"):
                    feature_cols.append(c)

            if len(df) < 30:
                results["regression"] = {
                    "skipped": True,
                    "reason": f"样本量不足（当前 {len(df)} 行，需至少 30 行），已跳过回归建模",
                }
                print(f"  ℹ️ 跳过回归训练: 样本量不足 ({len(df)} < 30)")
                raise _SkipModelTraining()

            if not feature_cols:
                # 特征工程兜底：提取日期周期特征与低基数分类频次编码
                date_col = column_map.get("order_date")
                if date_col and date_col in df.columns:
                    parsed_dt = pd.to_datetime(df[date_col], errors="coerce")
                    df = df.copy()
                    df["_fe_year"] = parsed_dt.dt.year.fillna(0)
                    df["_fe_month"] = parsed_dt.dt.month.fillna(0)
                    df["_fe_dow"] = parsed_dt.dt.dayofweek.fillna(0)
                    feature_cols.extend(["_fe_year", "_fe_month", "_fe_dow"])
                for c in list(df.columns):
                    if c in exclude_cols or c == amount_col or c in leaky_cols or c in feature_cols:
                        continue
                    if not pd.api.types.is_numeric_dtype(df[c]):
                        nunq = int(df[c].nunique(dropna=True))
                        if 2 <= nunq <= 20:
                            freq = df[c].value_counts(normalize=True)
                            fe_name = f"_fe_freq_{c}"
                            df[fe_name] = df[c].map(freq).fillna(0.0).astype(float)
                            feature_cols.append(fe_name)
                if not feature_cols:
                    results["regression"] = {
                        "skipped": True,
                        "reason": "没有可用数值或可编码特征列，已跳过销售金额回归建模",
                    }
                    print("  ℹ️ 跳过回归训练: 无可用特征列")
                    raise _SkipModelTraining()

            X = df[feature_cols].fillna(0)
            y = df[amount_col].fillna(0)

            # 随机切分而不是「前 80% / 后 20%」。
            # 电商 CSV 通常按时间排序，按顺序切会让测试集全是较晚的订单，
            # 训练/验证分布不一致，指标不可比。
            if len(df) >= 10:
                X_train, X_test, y_train, y_test = train_test_split(
                    X, y, test_size=0.2, random_state=42, shuffle=True)
            else:
                split = max(int(len(df) * 0.8), 1)
                X_train, X_test = X.iloc[:split], X.iloc[split:]
                y_train, y_test = y.iloc[:split], y.iloc[split:]
                if len(X_test) == 0:
                    X_test, y_test = X_train, y_train

            automl = AutoML()
            with _get_automl_fit_lock():
                automl.fit(
                    X_train=X_train, y_train=y_train,
                    time_budget=time_budget,
                    metric="r2",
                    task="regression",
                    seed=42,
                    n_jobs=1,
                    verbose=0,
                )

            y_pred = automl.predict(X_test)
            r2 = r2_score(y_test, y_pred)
            rmse = np.sqrt(mean_squared_error(y_test, y_pred))
            mae = mean_absolute_error(y_test, y_pred)

            # 保存
            joblib.dump(automl, os.path.join(output_dir, "sales_predictor.pkl"))
            joblib.dump(feature_cols, os.path.join(output_dir, "feature_names.pkl"))

            results["regression"] = {
                "best_model": str(automl.best_estimator).split("(")[0],
                "r2": r2, "rmse": rmse, "mae": mae,
                "training_time": automl.best_config_train_time,
                "features": len(feature_cols),
            }
            print(f"  ✅ 回归: {results['regression']['best_model']} R²={r2:.4f}")
        except _SkipModelTraining:
            pass
        except Exception as e:
            import traceback
            traceback.print_exc()
            results["regression"] = {"error": str(e), "hint": "该数据集无法训练销售预测模型，请检查是否缺少销售金额列"}
            print(f"  ❌ 回归训练失败: {e}")

    # ── 分类任务：退货预测 ──
    return_col = column_map.get("returned")
    if return_col and return_col in df.columns and normalize_return_series(df[return_col]).nunique() >= 2:
        print(f"🔧 训练分类模型（目标: {return_col}）...")
        try:
            feature_cols = []
            for c in df.columns:
                if c in exclude_cols or c in (amount_col, return_col):
                    continue
                if df[c].dtype in ("int64", "float64", "int32", "float32"):
                    feature_cols.append(c)

            if not feature_cols:
                raise ValueError(
                    "没有可用特征列（可用数值列已被全部排除）。"
                    "请检查退货列是否只有单一取值，或补充更多数值型特征列")

            X = df[feature_cols].fillna(0)
            y = normalize_return_series(df[return_col])

            # 少数类样本不足时，分层抽样会直接抛 sklearn 的 ValueError，用户看不懂；
            # 这里在切分前先给出明确的中文原因，让 UI 能清晰提示「小样本无法训练」。
            min_class_count = int(y.value_counts().min())
            if min_class_count < 2:
                raise ValueError(
                    f"退货标签中数量较少的类别只有 {min_class_count} 条样本，"
                    f"不足以训练退货预测模型（分层抽样要求每个类别至少 2 条）。"
                    f"请补充更多退货记录，或改用「品类退货率」等统计指标分析退货。"
                )

            if len(df) >= 10:
                X_train, X_test, y_train, y_test = train_test_split(
                    X, y, test_size=0.2, random_state=42, shuffle=True,
                    stratify=y if y.nunique() > 1 else None)
            else:
                split = max(int(len(df) * 0.8), 1)
                X_train, X_test = X.iloc[:split], X.iloc[split:]
                y_train, y_test = y.iloc[:split], y.iloc[split:]
                if len(X_test) == 0:
                    X_test, y_test = X_train, y_train

            # 退货只占 5% 左右，不做平衡的话模型会一律预测「不退货」，
            # Accuracy 很高但 Recall=0，业务上毫无预警价值。
            # FLAML 的 class_weight 只对部分估计器有效（LGBM 就会报参数错误），
            # 所以用最稳妥的办法：直接对训练集做过采样。
            min_class = int(y_train.value_counts().min())
            if min_class > 0:
                max_class = int(y_train.value_counts().max())
                target_n = min_class * 20  # 最多放大 20 倍，防止过拟合少数类
                if target_n > max_class:
                    maj_idx = y_train[y_train == y_train.mode()[0]].index
                    extra = maj_idx.to_series().sample(
                        n=target_n - max_class, replace=True, random_state=42).index
                    X_train = pd.concat([X_train, X_train.loc[extra]])
                    y_train = pd.concat([y_train, y_train.loc[extra]])
                    print(f"  ⚖️ 类别不平衡处理: 过采样多数类 {max_class} → {target_n} "
                          f"(少数类 {min_class})")

            automl = AutoML()
            with _get_automl_fit_lock():
                automl.fit(
                    X_train=X_train, y_train=y_train,
                    time_budget=time_budget,
                    metric="roc_auc",
                    task="classification",
                    seed=42,
                    n_jobs=1,
                    verbose=0,
                )

            y_pred = automl.predict(X_test)
            acc = accuracy_score(y_test, y_pred)
            try:
                y_proba = automl.predict_proba(X_test)
                if y_proba.shape[1] >= 2:
                    auc = roc_auc_score(y_test, y_proba[:, 1])
                else:
                    auc = 0.0
            except Exception:
                auc = 0.0

            # 类别不平衡时 Accuracy 会骗人（全预测「不退货」也能有 94%），必须补召回率
            pos_rate = float((y_test == 1).mean())
            recall = float(recall_score(y_test, y_pred, zero_division=0))
            precision = float(precision_score(y_test, y_pred, zero_division=0))
            tn, fp, fn, tp = confusion_matrix(y_test, y_pred, labels=[0, 1]).ravel()

            joblib.dump(automl, os.path.join(output_dir, "return_predictor.pkl"))

            # AUC≈0.5 说明模型没学到任何信号，这时必须明确告诉使用者，
            # 否则 Accuracy 0.94 会被误读成「模型很准」
            weak = auc < 0.60 or recall == 0
            warning = ""
            if recall == 0:
                warning = (f"模型从未报出任何退货单（TP=0，Recall=0），业务上等于没有预警能力。"
                           f"原因是退货仅占 {pos_rate:.1%}，模型选择了「全部预测为不退货」这一保守策略。")
            elif weak:
                warning = (f"⚠️ AUC={auc:.4f}，判别力很弱（0.5≈随机猜测），"
                           f"说明这批数据里退货与现有特征几乎无线性关系；"
                           f"Accuracy={acc:.4f} 只是因为 {pos_rate:.1%} 的订单本就不退货。"
                           f"请改用「品类退货率」等统计指标做分析。")

            results["classification"] = {
                "best_model": str(automl.best_estimator).split("(")[0],
                "accuracy": acc, "auc": auc,
                "recall": recall, "precision": precision,
                "positive_rate": pos_rate,
                "confusion_matrix": {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)},
                "weak_model": weak,
                "warning": warning,
                "training_time": automl.best_config_train_time,
                "features": len(feature_cols),
            }
            print(f"  ✅ 分类: {results['classification']['best_model']} Acc={acc:.4f} AUC={auc:.4f}")
            if weak:
                print(f"  ⚠️ 分类模型判别力过弱(AUC≈0.5)，已在结果中标注不可用于业务判断")
        except Exception as e:
            import traceback
            traceback.print_exc()
            results["classification"] = {
                "error": str(e),
                "hint": "该数据集无法训练退货预测模型，请检查退货正样本数量是否足够（至少 2 条），或退货列是否只有单一取值。",
            }
            print(f"  ❌ 分类训练失败: {e}")
    else:
        if not return_col:
            print("  ⚠️ 跳过退货模型：数据里没有识别到「退货标识」列")
        elif return_col not in df.columns:
            print(f"  ⚠️ 跳过退货模型：映射列「{return_col}」在清洗后的数据里不存在")
        else:
            print(f"  ⚠️ 跳过退货模型：列「{return_col}」只有单一取值，无法做二分类")

    # 关键：模型文件没生成时，把这个事实明确记下来，
    # 否则下游（智能对话/可视化）会读到上一次的旧模型，用户完全不知情。
    results["artifacts_ok"] = {
        "sales_predictor": os.path.exists(os.path.join(output_dir, "sales_predictor.pkl")),
        "return_predictor": os.path.exists(os.path.join(output_dir, "return_predictor.pkl")),
    }
    missing = [k for k, ok in results["artifacts_ok"].items() if not ok]
    if missing:
        results["artifacts_warning"] = (
            f"以下模型未成功生成: {', '.join(missing)}。"
            "此时智能对话页若展示预测结果，用的是上一次遗留的旧模型，请重新上传数据或查看上方错误。")

    return results

"""
AutoML 模块 — 使用 FLAML 自动训练并对比多模型
演示：用户发起"自动建模"，Agent 调用此模块，输出最优方案
支持动态数据源：可通过 data_path 或直接传入 DataFrame
"""
import os
import pandas as pd
import numpy as np
from app.config import CLEANED_DATA_PATH, AUTOML_TIME_BUDGET, STORAGE_LOGS_DIR


def _automl_log_path(filename: str) -> str:
    os.makedirs(STORAGE_LOGS_DIR, exist_ok=True)
    return os.path.join(STORAGE_LOGS_DIR, filename)


def load_data(data_path: str = None):
    """
    加载预处理后的完整数据

    Args:
        data_path: 可选，指定数据文件路径。默认使用 config.CLEANED_DATA_PATH
    """
    path = data_path or CLEANED_DATA_PATH
    if not os.path.exists(path):
        raise FileNotFoundError(f"数据文件不存在: {path}")

    df = pd.read_csv(path)
    if 'order_date' in df.columns:
        df['order_date'] = pd.to_datetime(df['order_date'], errors='coerce')

    if 'returned' in df.columns and df['returned'].dtype == 'object':
        df['returned'] = df['returned'].map({'Yes': 1, 'No': 0})

    return df


def prepare_features(df, target_col):
    """自动提取数值特征"""
    exclude = ['order_id', 'customer_id', 'product_id', 'order_date',
               'payment_method', 'category', 'region', 'customer_gender',
               target_col]
    features = [c for c in df.columns if c not in exclude]
    features = [c for c in features if df[c].dtype in ('int64', 'float64', 'int32', 'float32')]

    X = df[features].fillna(0)
    y = df[target_col]

    return X, y, features


def run_automl_classification(time_budget=AUTOML_TIME_BUDGET, df=None, data_path=None):
    """
    运行 AutoML 分类任务（退货预测）

    Args:
        time_budget: 时间预算（秒）
        df: 可选，直接传入 DataFrame（优先于 data_path）
        data_path: 可选，数据文件路径

    Returns:
        dict: {best_model, best_config, accuracy, auc, training_time}
    """
    from flaml import AutoML

    if df is None:
        df = load_data(data_path)
    X, y, feature_names = prepare_features(df, target_col='returned')

    # 按时间分 train/test
    split = int(len(df) * 0.8)
    X_train, X_test = X.iloc[:split], X.iloc[split:]
    y_train, y_test = y.iloc[:split], y.iloc[split:]

    automl = AutoML()
    settings = {
        "time_budget": time_budget,
        "metric": "roc_auc",
        "task": "classification",
        "log_file_name": _automl_log_path("automl_classification.log"),
        "seed": 42,
        "n_jobs": 1,
    }

    automl.fit(X_train=X_train, y_train=y_train, **settings)

    # 评估
    from sklearn.metrics import accuracy_score, roc_auc_score

    y_pred = automl.predict(X_test)
    y_proba = automl.predict_proba(X_test)[:, 1] if hasattr(automl, 'predict_proba') else None

    acc = accuracy_score(y_test, y_pred)
    auc = roc_auc_score(y_test, y_proba) if y_proba is not None else 0.0

    result = {
        "best_model": str(automl.best_estimator).split("(")[0],
        "best_config": automl.best_config,
        "accuracy": acc,
        "auc": auc,
        "training_time": automl.best_config_train_time,
    }
    return result


def run_automl_regression(time_budget=AUTOML_TIME_BUDGET, df=None, data_path=None):
    """
    运行 AutoML 回归任务（销售金额预测）

    Args:
        time_budget: 时间预算（秒）
        df: 可选，直接传入 DataFrame（优先于 data_path）
        data_path: 可选，数据文件路径

    Returns:
        dict: {best_model, best_config, rmse, mae, r2, training_time}
    """
    from flaml import AutoML

    if df is None:
        df = load_data(data_path)
    X, y, feature_names = prepare_features(df, target_col='total_amount')

    split = int(len(df) * 0.8)
    X_train, X_test = X.iloc[:split], X.iloc[split:]
    y_train, y_test = y.iloc[:split], y.iloc[split:]

    automl = AutoML()
    settings = {
        "time_budget": time_budget,
        "metric": "r2",
        "task": "regression",
        "log_file_name": _automl_log_path("automl_regression.log"),
        "seed": 42,
        "n_jobs": 1,
    }

    automl.fit(X_train=X_train, y_train=y_train, **settings)

    from sklearn.metrics import mean_squared_error, mean_absolute_error, r2_score

    y_pred = automl.predict(X_test)
    rmse = np.sqrt(mean_squared_error(y_test, y_pred))
    mae = mean_absolute_error(y_test, y_pred)
    r2 = r2_score(y_test, y_pred)

    result = {
        "best_model": str(automl.best_estimator).split("(")[0],
        "best_config": automl.best_config,
        "rmse": rmse,
        "mae": mae,
        "r2": r2,
        "training_time": automl.best_config_train_time,
    }
    return result


def automl_compare(df=None, data_path=None):
    """
    运行 AutoML 对比（回归 + 分类），输出格式化报告
    可用于 Agent Tool 调用

    Args:
        df: 可选，直接传入 DataFrame
        data_path: 可选，数据文件路径
    """
    lines = ["## 🤖 AutoML 自动建模对比\n"]

    # 回归任务
    try:
        reg = run_automl_regression(time_budget=AUTOML_TIME_BUDGET, df=df, data_path=data_path)
        lines.append("### 回归任务：销售金额预测")
        lines.append(f"- 最优模型: **{reg['best_model']}**")
        lines.append(f"- R²: {reg['r2']:.4f}")
        lines.append(f"- RMSE: {reg['rmse']:.2f}")
        lines.append(f"- MAE: {reg['mae']:.2f}")
        lines.append(f"- 训练耗时: {reg['training_time']:.1f}s")
        lines.append("")
    except Exception as e:
        lines.append(f"### 回归任务: 失败 ({e})\n")

    # 分类任务
    try:
        cls = run_automl_classification(time_budget=AUTOML_TIME_BUDGET, df=df, data_path=data_path)
        lines.append("### 分类任务：退货预测")
        lines.append(f"- 最优模型: **{cls['best_model']}**")
        lines.append(f"- Accuracy: {cls['accuracy']:.4f}")
        lines.append(f"- AUC: {cls['auc']:.4f}")
        lines.append(f"- 训练耗时: {cls['training_time']:.1f}s")
        lines.append("")
    except Exception as e:
        lines.append(f"### 分类任务: 失败 ({e})\n")

    lines.append(f"> AutoML 时间预算: {AUTOML_TIME_BUDGET}s，使用 FLAML 框架")
    return "\n".join(lines)


if __name__ == "__main__":
    print(automl_compare())

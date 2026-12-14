"""
自动数据管道 — 上传任意电商 CSV → 自动列名识别 → 预处理 → RFM 分群 → 模型训练
支持上传新数据后一键完成全流程，输出可直接供 Agent / AutoML / 多模态使用
"""
import os
import re
import sys
import warnings
import numpy as np
import pandas as pd
from datetime import datetime as dt
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler, LabelEncoder
from sklearn.model_selection import train_test_split

warnings.filterwarnings("ignore")

# ═══════════════════════════════════════════════════════════
# 电商列名模式库（支持中英文模糊匹配）
# ═══════════════════════════════════════════════════════════

COLUMN_PATTERNS = {
    "order_id": [
        "order_id", "订单号", "order_number", "订单编号", "id", "orderid",
        "order_no", "ordernumber", "orderno",
    ],
    "customer_id": [
        "customer_id", "客户id", "user_id", "buyer_id", "会员号", "customerid",
        "userid", "cust_id", "buyerid", "客户编号", "会员id",
    ],
    "category": [
        "category", "品类", "product_category", "类别", "item_type", "cat",
        "产品类别", "商品类别", "类目", "product_type", "producttype",
    ],
    "total_amount": [
        "total_amount", "金额", "sales", "price", "销售额", "实付", "amount",
        "total", "revenue", "收入", "总价", "支付金额", "成交额", "订单金额",
        "total_price", "totalprice", "sum_amount",
    ],
    "returned": [
        "returned", "退货", "is_return", "return_status", "是否退货", "return",
        "退货标识", "is_returned", "has_return", "退款", "refund",
    ],
    "order_date": [
        "order_date", "日期", "date", "下单时间", "purchase_date", "orderdate",
        "时间", "下单日期", "交易时间", "创建时间", "created_at", "createdat",
        "purchasedate", "datetime",
    ],
    "region": [
        "region", "地区", "city", "省份", "location", "城市", "area",
        "收货地区", "地址", "province", "state", "country",
    ],
    "quantity": [
        "quantity", "数量", "qty", "件数", "num", "购买数量",
        "销售数量", "units",
    ],
    "product_id": [
        "product_id", "商品id", "item_id", "productid", "itemid", "sku",
        "商品编号", "货号", "product_code", "productcode",
    ],
    "payment_method": [
        "payment_method", "支付方式", "payment", "pay_type", "paymethod",
        "付款方式", "paytype",
    ],
    "customer_gender": [
        "customer_gender", "性别", "gender", "sex", "用户性别",
    ],
    "cost_price": [
        "cost_price", "成本", "cost", "进价", "成本价", "costprice",
        "进货价", "unit_cost",
    ],
    "shipping_fee": [
        "shipping_fee", "运费", "shipping", "freight", "快递费",
        "shipping_cost", "物流费",
    ],
    "profit_margin": [
        "profit_margin", "利润", "profit", "毛利", "profitmargin",
    ],
}

# 关键列（缺失时影响功能但不会完全阻止）
CRITICAL_COLUMNS = ["total_amount", "order_date"]
# 影响 RFM 的列
RFM_COLUMNS = ["customer_id", "order_date", "total_amount"]
# 影响分类模型的列
CLASSIFICATION_COLUMNS = ["returned"]

# 退货/未退货的常见取值（统一小写后匹配）。
# pandas 3 起字符串列默认是 str dtype（不再是 object），所以判断「是不是文本列」
# 必须用 is_numeric_dtype，不能再用 dtype == "object"。
_RETURN_TRUE = {
    "yes", "y", "true", "1", "1.0", "是", "退货", "已退", "退款",
    "returned", "return", "returned_true",
}
_RETURN_FALSE = {
    "no", "n", "false", "0", "0.0", "否", "未退", "未退货", "不退货",
    "not_returned", "none", "",
}


def normalize_return_series(series: pd.Series) -> pd.Series:
    """把退货标识统一成 0/1 整数列。

    兼容「是/否、Yes/No、True/False、1/0、退货/未退货」等写法；
    无法识别的取值按 0（未退货）处理，避免整列变 NaN。
    """
    if pd.api.types.is_numeric_dtype(series):
        return pd.to_numeric(series, errors="coerce").fillna(0).astype(int)
    tokens = series.astype(str).str.strip().str.lower()
    mapped = tokens.map(
        lambda v: 1 if v in _RETURN_TRUE else (0 if v in _RETURN_FALSE else np.nan)
    )
    return pd.to_numeric(mapped, errors="coerce").fillna(0).astype(int)


# ═══════════════════════════════════════════════════════════
# 列名匹配打分规则
# ═══════════════════════════════════════════════════════════
# 做「包含匹配」时关键词要求的最短长度。
# 短于这个长度的关键词（如 id / cat / num / date / cost）不允许参与包含匹配，
# 否则 'id' 会命中 customer_id、'count' 会命中 discount、'cost' 会命中 shipping_cost。
SUBSTR_MIN_LEN = 5

# 非字母数字（含中文）都当作分隔符，用于把 total_amount 切成 ['total', 'amount']
_TOKEN_SPLIT = re.compile(r"[^0-9a-z\u4e00-\u9fff]+")


def _compact(text):
    """去掉空格 / 下划线 / 连字符等分隔符并转小写，用于跨写法比较列名。

    例如 "Order Date" / "order_date" / "OrderDate" 都归一成 "orderdate"。
    """
    return _TOKEN_SPLIT.sub("", str(text).lower())


def match_score(col_lower, kw_lower, kw_index):
    """
    给「一个列名」和「一个关键词」的匹配程度打分，分数越高越可信。

    返回三元组 (score, -kw_index, len(kw_lower))，可以直接用大小比较：
      - score 越大越优先
      - score 相同时，关键词在列表里排得越靠前越优先（-index 越大）
      - 再相同，关键词越长（越具体）越优先

    分档：
      100 = 完全相等（忽略大小写与空格/下划线等分隔符）
              price vs price；Order Date vs order_date
       80 = 关键词是列名里的一个「词」 cost   vs shipping_cost
       40 = 关键词是列名的子串  （仅限长度 >= SUBSTR_MIN_LEN）
        0 = 不匹配
    """
    col_compact = _compact(col_lower)
    kw_compact = _compact(kw_lower)

    # 第 1 档：完全相等，最可信（Order Date / order_date / OrderDate 等价）
    if col_lower == kw_lower or (col_compact and col_compact == kw_compact):
        return (100, -kw_index, len(kw_compact))

    # 第 2 档：按分隔符切开后，关键词等于其中某一个词
    tokens = [_compact(t) for t in _TOKEN_SPLIT.split(col_lower) if t]
    if len(kw_compact) >= SUBSTR_MIN_LEN and kw_compact in tokens:
        return (80, -kw_index, len(kw_compact))

    # 第 3 档：子串包含（只放「关键词 ⊂ 列名」这一个方向）
    if len(kw_compact) >= SUBSTR_MIN_LEN and kw_compact in col_compact:
        return (40, -kw_index, len(kw_compact))

    return (0, -kw_index, len(kw_compact))


def detect_columns(df: pd.DataFrame) -> dict:
    """
    自动识别 DataFrame 中的列名映射

    Args:
        df: 原始 DataFrame

    Returns:
        dict: {role: original_column_name}，未识别的 role 值为 None
    """
    columns = df.columns.tolist()
    mapping = {role: None for role in COLUMN_PATTERNS}

    # ① 穷举所有 (角色, 列) 组合，每个组合取「最匹配的那个关键词」的分数。
    #    注意这里是全表扫完再挑最优，而不是扫到第一个就用。
    candidates = []
    for role, keywords in COLUMN_PATTERNS.items():
        for col in columns:
            col_lower = col.lower().strip()
            best = max(
                match_score(col_lower, kw.lower().strip(), kw_index)
                for kw_index, kw in enumerate(keywords)
            )
            if best[0] > 0:
                candidates.append((best, role, col))

    # ② 按分数从高到低依次「认领」：
    #    - 每个角色只认领一次
    #    - 每一列只能被一个角色领走（占位保护），避免 price 同时被
    #      total_amount 和 cost_price 抢走
    candidates.sort(key=lambda item: item[0], reverse=True)
    used_cols = set()
    for best, role, col in candidates:
        if mapping[role] is not None or col in used_cols:
            continue
        mapping[role] = col
        used_cols.add(col)

    return mapping


def detect_columns_report(df: pd.DataFrame, total_rows: int = None) -> str:
    """生成列名识别报告（Markdown 格式，供 UI 展示）"""
    mapping = detect_columns(df)
    columns = df.columns.tolist()
    rows = total_rows if total_rows is not None else len(df)

    lines = ["## 📋 列名识别结果\n"]
    lines.append(f"上传文件共 **{len(columns)}** 列，**{rows}** 行\n")

    # 已识别列
    identified = {k: v for k, v in mapping.items() if v is not None}
    if identified:
        lines.append("### ✅ 已识别列")
        lines.append("| 角色 | 原始列名 |")
        lines.append("|------|----------|")
        role_names = {
            "order_id": "订单 ID", "customer_id": "客户 ID",
            "category": "品类", "total_amount": "销售金额",
            "returned": "退货标识", "order_date": "订单日期",
            "region": "地区", "quantity": "数量",
            "product_id": "商品 ID", "payment_method": "支付方式",
            "customer_gender": "客户性别", "cost_price": "成本价",
            "shipping_fee": "运费", "profit_margin": "利润率",
        }
        for role, col in identified.items():
            label = role_names.get(role, role)
            lines.append(f"| {label} | `{col}` |")

    # 未识别关键列
    missing_critical = [r for r in CRITICAL_COLUMNS if mapping.get(r) is None]
    missing_rfm = [r for r in RFM_COLUMNS if mapping.get(r) is None]
    missing_cls = [r for r in CLASSIFICATION_COLUMNS if mapping.get(r) is None]

    if missing_critical:
        lines.append(f"\n### ⚠️ 未识别关键列")
        missing_labels = {
            "total_amount": "销售金额（必须）",
            "order_date": "订单日期（必须）",
        }
        for r in missing_critical:
            lines.append(f"- {missing_labels.get(r, r)}")
        lines.append(f"\n> 可用列: {', '.join(f'`{c}`' for c in columns)}")
        lines.append("> 请在下方手动指定对应列名")

    if missing_rfm and any(mapping.get(r) for r in RFM_COLUMNS):
        lines.append(f"\n### 💡 提示")
        if mapping.get("customer_id") is None:
            lines.append("- 未识别客户 ID 列，将跳过 RFM 客户分群")
        if mapping.get("returned") is None:
            lines.append("- 未识别退货列，将跳过退货预测模型")

    # 未被识别的列
    used_cols = set(v for v in mapping.values() if v is not None)
    unused = [c for c in columns if c not in used_cols]
    if unused:
        lines.append(f"\n### 🔹 未映射列（将作为特征保留）")
        lines.append(", ".join(f"`{c}`" for c in unused))

    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════
# 自动预处理
# ═══════════════════════════════════════════════════════════

def auto_preprocess(df: pd.DataFrame, column_map: dict) -> pd.DataFrame:
    """
    自动预处理管道

    Args:
        df: 原始 DataFrame
        column_map: detect_columns 返回的列名映射

    Returns:
        清洗后的 DataFrame
    """
    df = df.copy()

    # 1. 解析日期列
    date_col = column_map.get("order_date")
    if date_col and date_col in df.columns:
        df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
        # 保存一份干净的日期列
        df["_order_date_parsed"] = df[date_col]

    # 2. 处理退货列（Yes/No、是否 → 1/0）
    #    注意：pandas 3 的字符串列 dtype 是 str 而不是 object，
    #    所以这里不能再用 dtype == "object" 判断，否则整段被跳过，
    #    后面 astype(int) 就会因为 "No"/"Yes" 直接抛错、退货模型训练失败。
    return_col = column_map.get("returned")
    if return_col and return_col in df.columns:
        df[return_col] = normalize_return_series(df[return_col])

    # 3. 填充缺失值（注意：这一步在计算利润之前执行，
    #    后面新算出来的 NaN 不会被这里填充，会原样保留 —— 这正是我们要的）
    for col in df.columns:
        if df[col].dtype in ("int64", "float64", "int32", "float32"):
            df[col] = df[col].fillna(df[col].median() if df[col].notna().any() else 0)
        else:
            df[col] = df[col].fillna("Unknown")

    # 4. 计算衍生特征（利润）
    #    三种来源，可信度从高到低：provided(数据自带) > computed(算得出来) > unavailable(算不出)
    #    算不出来就留 NaN，绝不用「20% 利润率」这种拍脑袋的假设填数
    amount_col = column_map.get("total_amount")
    cost_col = column_map.get("cost_price")
    ship_col = column_map.get("shipping_fee")
    qty_col = column_map.get("quantity")
    profit_col = column_map.get("profit_margin")

    if profit_col and profit_col in df.columns:
        # ① 数据本身就带利润列 —— 最可信，直接沿用
        df["profit_margin"] = pd.to_numeric(df[profit_col], errors="coerce")
        df.attrs["profit_source"] = "provided"

    elif amount_col in df.columns and cost_col in df.columns:
        # ② 有收入也有成本 → 真算。注意 cost_price 是「单位成本」，要乘数量
        total_cost = pd.to_numeric(df[cost_col], errors="coerce").fillna(0)
        if qty_col in df.columns:
            total_cost = total_cost * pd.to_numeric(df[qty_col], errors="coerce").fillna(1)
        df["profit_margin"] = pd.to_numeric(df[amount_col], errors="coerce") - total_cost
        if ship_col in df.columns:
            df["profit_margin"] = df["profit_margin"] - pd.to_numeric(df[ship_col], errors="coerce").fillna(0)
        df.attrs["profit_source"] = "computed"

    else:
        # ③ 没有成本列 —— 不编造，标记为不可用
        df["profit_margin"] = np.nan
        df.attrs["profit_source"] = "unavailable"

    if "total_amount" not in df.columns and amount_col in df.columns:
        df["total_amount"] = df[amount_col]

    return df


def profit_is_available(df: pd.DataFrame) -> bool:
    """
    判断这份数据的利润列是否可以拿来讲业务结论。

    返回 False 的两种情况：
      - 原始 CSV 里既没有利润列、也没有成本列（利润无法推算）
      - 利润列整列都是空值

    下游面板/报告一律先过这个函数，避免把 NaN 当成 0 报出去。
    """
    if df is None or "profit_margin" not in df.columns:
        return False
    if df.attrs.get("profit_source") == "unavailable":
        return False
    return bool(pd.to_numeric(df["profit_margin"], errors="coerce").notna().any())


# ═══════════════════════════════════════════════════════════
# RFM 客户分群
# ═══════════════════════════════════════════════════════════

def compute_rfm(df: pd.DataFrame, column_map: dict) -> pd.DataFrame:
    """
    计算 RFM 特征并进行 K-Means 聚类

    Args:
        df: 预处理后的 DataFrame
        column_map: 列名映射

    Returns:
        含 Segment / Recency / Frequency / Monetary 列的客户分群 DataFrame
    """
    cust_col = column_map.get("customer_id")
    date_col = column_map.get("order_date")
    amount_col = column_map.get("total_amount")

    if not all([cust_col, date_col, amount_col]):
        print("⚠️ 缺少 customer_id / order_date / total_amount，跳过 RFM 分群")
        return pd.DataFrame()

    if cust_col not in df.columns or date_col not in df.columns or amount_col not in df.columns:
        print("⚠️ 关键列在数据中不存在，跳过 RFM 分群")
        return pd.DataFrame()

    # 使用已解析的日期列
    date_series = df["_order_date_parsed"] if "_order_date_parsed" in df.columns else pd.to_datetime(df[date_col], errors="coerce")

    rfm_df = df[[cust_col, date_col, amount_col]].copy()
    rfm_df["_date"] = date_series
    rfm_df = rfm_df.dropna(subset=["_date", amount_col])

    if len(rfm_df) == 0:
        print("⚠️ 有效数据为空，跳过 RFM 分群")
        return pd.DataFrame()

    # 参考日期
    ref_date = rfm_df["_date"].max() + pd.Timedelta(days=1)

    # 按客户聚合
    rfm_agg = rfm_df.groupby(cust_col).agg(
        Recency=("_date", lambda x: (ref_date - x.max()).days),
        Frequency=("_date", "count"),
        Monetary=(amount_col, "sum"),
    ).reset_index()

    if len(rfm_agg) < 4:
        print(f"⚠️ 客户数 ({len(rfm_agg)}) 不足 4，无法聚类")
        rfm_agg["Segment"] = "一般客户"
        rfm_agg["Cluster"] = 0
        return rfm_agg

    # K-Means 聚类
    scaler = StandardScaler()
    X = scaler.fit_transform(rfm_agg[["Recency", "Frequency", "Monetary"]])

    k = min(4, len(rfm_agg))
    kmeans = KMeans(n_clusters=k, random_state=42, n_init=10)
    rfm_agg["Cluster"] = kmeans.fit_predict(X)

    # 按 Monetary 均值排序分配标签
    cluster_stats = rfm_agg.groupby("Cluster")["Monetary"].mean().sort_values(ascending=False)
    label_map = {}
    labels = ["高价值客户", "潜力客户", "一般客户", "流失风险客户"]
    for i, (cluster_id, _) in enumerate(cluster_stats.items()):
        label_map[cluster_id] = labels[i] if i < len(labels) else f"分群{cluster_id}"

    rfm_agg["Segment"] = rfm_agg["Cluster"].map(label_map)

    return rfm_agg


# ═══════════════════════════════════════════════════════════
# 模型训练
# ═══════════════════════════════════════════════════════════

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
        output_dir = os.path.dirname(os.path.abspath(__file__))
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

            if not feature_cols:
                raise ValueError(
                    "没有可用特征列（可用数值列已被全部排除，通常是因为数据里只有金额列本身）。"
                    "请补充品类/客户/日期等特征列后再训练")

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


# ═══════════════════════════════════════════════════════════
# 主入口：一键运行全流程
# ═══════════════════════════════════════════════════════════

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
        import config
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
            from sql_rag.data_standardizer import activate_wide_data_source
            std_df, _ = activate_wide_data_source(
                df, wide_db_path,
                column_map=column_map,
            )
        else:
            from sql_rag.data_standardizer import standardize_dataframe, build_wide_db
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


# ═══════════════════════════════════════════════════════════
# 测试入口
# ═══════════════════════════════════════════════════════════

if __name__ == "__main__":
    import sys

    # 测试：用原始预处理数据跑管道
    project_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    test_csv = os.path.join(project_dir, "预处理", "预处理结果.csv")

    if os.path.exists(test_csv):
        print(f"测试数据: {test_csv}\n")
        results = run_full_pipeline(test_csv, time_budget=30)
        print("\n" + pipeline_summary(results))
    else:
        print(f"测试数据不存在: {test_csv}")
        print("用法: python auto_pipeline.py <your_csv_path>")

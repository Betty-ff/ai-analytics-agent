"""电商列名模式库与退货值标准化辅助。"""
from __future__ import annotations

import pandas as pd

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
    # ── Phase 2 (M2.1) 扩展 16 个电商标准角色（14 → 30） ──
    "order_line_no": [
        "order_line_no", "order_item_id", "line_no", "行号", "明细行号",
    ],
    "order_status": [
        "order_status", "status", "订单状态", "状态", "state_status",
    ],
    "channel": [
        "channel", "渠道", "order_channel", "source", "来源渠道", "获客渠道",
    ],
    "unit_price": [
        "unit_price", "单价", "item_price", "product_price", "标价",
    ],
    "gross_amount": [
        "gross_amount", "原价总额", "商品总额", "subtotal", "gross_sales",
    ],
    "discount_amount": [
        "discount_amount", "discount", "折扣", "优惠金额", "明细折扣",
    ],
    "coupon_amount": [
        "coupon_amount", "coupon", "优惠券", "代金券", "券金额",
    ],
    "tax_amount": [
        "tax_amount", "tax", "税额", "税金", "vat",
    ],
    "paid_at": [
        "paid_at", "payment_date", "pay_time", "支付时间", "付款时间",
    ],
    "sku_id": [
        "sku_id", "sku_code", "规格编码", "skuid",
    ],
    "product_name": [
        "product_name", "商品名称", "产品名称", "title", "item_name",
    ],
    "sub_category": [
        "sub_category", "二级类目", "子类目", "subcategory", "product_sub_category",
    ],
    "brand": [
        "brand", "品牌", "vendor", "brand_name",
    ],
    "warehouse_id": [
        "warehouse_id", "warehouse", "仓库", "仓编码", "fulfillment_center",
    ],
    "shipped_at": [
        "shipped_at", "ship_date", "发货时间", "shipping_date",
    ],
    "delivered_at": [
        "delivered_at", "delivery_date", "签收时间", "送达时间", "order_delivered_customer_date",
    ],
    "delivery_time_days": [
        "delivery_time_days", "delivery_days", "配送天数", "履约天数", "发货时效",
    ],
    "customer_name": [
        "customer_name", "客户姓名", "用户名", "buyer_name",
    ],
    "customer_age": [
        "customer_age", "age", "年龄", "用户年龄",
    ],
    "country": [
        "country", "国家", "region_country",
    ],
    "province": [
        "province", "省份", "customer_state", "省",
    ],
    "city": [
        "city", "城市", "customer_city", "市",
    ],
    "return_date": [
        "return_date", "退货日期", "退款日期", "refund_date",
    ],
    "return_reason": [
        "return_reason", "reason", "退货原因", "退款原因",
    ],
    "refund_amount": [
        "refund_amount", "退款金额", "退货金额", "refund_amt",
    ],
    "review_score": [
        "review_score", "rating", "评分", "满意度", "星级",
    ],
}

# 关键列（缺失时影响功能但不会完全阻止）
CRITICAL_COLUMNS = ["total_amount", "order_date"]


class _SkipModelTraining(Exception):
    """内部控制异常：用于样本不足或无可用特征时优雅跳过建模。"""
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

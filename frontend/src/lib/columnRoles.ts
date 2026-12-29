export interface ColumnRoleDef {
  role: string;
  label: string;
  required?: boolean;
  hint: string;
}

export interface ColumnRoleGroup {
  key: 'required' | 'common' | 'extended';
  title: string;
  description: string;
  roles: ColumnRoleDef[];
}

export const REQUIRED_COLUMN_ROLES = ['order_date', 'total_amount'] as const;

export const COLUMN_ROLE_GROUPS: ColumnRoleGroup[] = [
  {
    key: 'required',
    title: '必填核心字段',
    description: '构建趋势看板、指标计算与标准化宽表所必需的字段',
    roles: [
      { role: 'order_date', label: '下单日期', required: true, hint: '支持日期或时间字符串，如 2024-05-01' },
      { role: 'total_amount', label: '销售额 / 实付金额', required: true, hint: '数值型金额列，用于 GMV 与 AOV 统计' },
    ],
  },
  {
    key: 'common',
    title: '常用业务字段',
    description: '用于多维切片、RFM 客户分群、退货分析与利润看板',
    roles: [
      { role: 'order_id', label: '订单号', hint: '唯一订单标识，用于订单去重计数' },
      { role: 'customer_id', label: '客户 ID', hint: '用于复购与 RFM 客户分群' },
      { role: 'category', label: '商品品类', hint: '用于品类占比、退货率对比' },
      { role: 'region', label: '收货地区 / 城市', hint: '用于区域销售分布' },
      { role: 'returned', label: '是否退货', hint: '缺失时退货分析与预测工具将自动降级提示' },
      { role: 'quantity', label: '购买数量', hint: '单笔订单商品件数' },
      { role: 'channel', label: '销售渠道', hint: '获客或成交渠道（如 APP / Web）' },
      { role: 'profit_margin', label: '利润 / 毛利', hint: '用于利润分析看板' },
      { role: 'payment_method', label: '支付方式', hint: '如支付宝、微信、信用卡' },
      { role: 'product_id', label: '商品 ID', hint: 'SKU 或商品编码' },
      { role: 'cost_price', label: '成本价', hint: '进货成本，辅助利润核算' },
      { role: 'shipping_fee', label: '运费', hint: '物流配送费用' },
    ],
  },
  {
    key: 'extended',
    title: '扩展电商标准字段',
    description: '明细行、折扣优惠、履约配送、地域层级、退款与评价等进阶字段（按需映射）',
    roles: [
      { role: 'order_status', label: '订单状态', hint: '如 completed / paid / cancelled' },
      { role: 'order_line_no', label: '明细行号', hint: '一单多品时的行号' },
      { role: 'unit_price', label: '商品单价', hint: '单件商品售价' },
      { role: 'gross_amount', label: '原价总额', hint: '折前商品总额' },
      { role: 'discount_amount', label: '折扣金额', hint: '促销或明细折扣' },
      { role: 'coupon_amount', label: '优惠券金额', hint: '代金券抵扣金额' },
      { role: 'tax_amount', label: '税额', hint: '增值税或其他税费' },
      { role: 'paid_at', label: '支付时间', hint: '实际付款时间戳' },
      { role: 'sku_id', label: '规格编码 (SKU)', hint: '细粒度规格 ID' },
      { role: 'product_name', label: '商品名称', hint: '商品标题或品名' },
      { role: 'sub_category', label: '二级类目', hint: '细分类目' },
      { role: 'brand', label: '品牌', hint: '商品品牌名' },
      { role: 'warehouse_id', label: '仓库编码', hint: '履约仓库或发货中心标识' },
      { role: 'shipped_at', label: '发货时间', hint: '订单出库发货时间戳' },
      { role: 'delivered_at', label: '签收时间', hint: '客户确认送达时间戳' },
      { role: 'delivery_time_days', label: '配送天数', hint: '从下单/发货到签收的履约时长' },
      { role: 'customer_name', label: '客户姓名', hint: '买家名称或昵称' },
      { role: 'customer_gender', label: '客户性别', hint: '用户画像字段' },
      { role: 'customer_age', label: '客户年龄', hint: '用户画像字段' },
      { role: 'country', label: '国家', hint: '国家或大区层级' },
      { role: 'province', label: '省份', hint: '省/州级行政区' },
      { role: 'city', label: '城市', hint: '地级市/城市层级' },
      { role: 'return_date', label: '退货日期', hint: '售后退货或退款发起日期' },
      { role: 'return_reason', label: '退货原因', hint: '售后归因字段' },
      { role: 'refund_amount', label: '退款金额', hint: '实际售后退款金额' },
      { role: 'review_score', label: '评价星级', hint: '用户满意度评分（1-5）' },
    ],
  },
];

export const ALL_COLUMN_ROLES: ColumnRoleDef[] = COLUMN_ROLE_GROUPS.flatMap((g) => g.roles);

export const ROLE_LABEL_MAP: Record<string, string> = Object.fromEntries(
  ALL_COLUMN_ROLES.map((r) => [r.role, r.label])
);

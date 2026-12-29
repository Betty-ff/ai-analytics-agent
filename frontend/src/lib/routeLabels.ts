import type { BadgeProps } from '@/components/ui/badge';
import type { RouteLayer, ToolTraceEntry } from '@/api/types';

export interface RouteLayerMeta {
  layer: RouteLayer;
  label: string;
  shortLabel: string;
  description: string;
  tone: 'success' | 'info' | 'accent' | 'purple' | 'cyan' | 'warning' | 'neutral';
}

export const ROUTE_LAYER_META: Record<RouteLayer, RouteLayerMeta> = {
  verified_query: {
    layer: 'verified_query',
    label: 'L0 已验证模板',
    shortLabel: '已验证模板',
    description: '高置信命中当前工作空间/语义包下已验证的只读 SQL 问答模板，零额外模型调用。',
    tone: 'success',
  },
  metric_layer: {
    layer: 'metric_layer',
    label: 'L1 受控指标层',
    shortLabel: 'L1 指标',
    description: '命中已注册的受控指标 SQL 模板，口径确定、零自由拼接。',
    tone: 'success',
  },
  semantic_layer: {
    layer: 'semantic_layer',
    label: 'L2 语义组合引擎',
    shortLabel: 'L2 语义层',
    description: '通过「度量 × 维度 × 聚合」白名单安全编译生成只读 SQL。',
    tone: 'info',
  },
  text_to_sql: {
    layer: 'text_to_sql',
    label: 'L3 只读 Text-to-SQL',
    shortLabel: 'L3 SQL',
    description: '受控 Prompt 生成单条只读 SQL，并经 SQLite Authorizer 安全护栏校验。',
    tone: 'accent',
  },
  diagnosis: {
    layer: 'diagnosis',
    label: '四步诊断工作流',
    shortLabel: '诊断',
    description: '按「概览 → 对比 → 归因 → 建议」结构化执行业务异常诊断。',
    tone: 'purple',
  },
  rag: {
    layer: 'rag',
    label: 'RAG 知识检索',
    shortLabel: '知识库',
    description: '通过混合检索（TF-IDF + 向量 + 重排）与证据校验回答口径或文档问题。',
    tone: 'cyan',
  },
  rag_insufficient: {
    layer: 'rag_insufficient',
    label: '证据不足拒答',
    shortLabel: '证据拦截',
    description: '知识库证据充分性校验未通过，系统触发护栏拒绝编造结论。',
    tone: 'warning',
  },
  ml_tool: {
    layer: 'ml_tool',
    label: '机器学习分析工具',
    shortLabel: 'ML 工具',
    description: '调用销售预测、RFM 客户分群、退货预测或特征重要性模型工具。',
    tone: 'warning',
  },
  direct_llm: {
    layer: 'direct_llm',
    label: '直接对话',
    shortLabel: '对话',
    description: '由助手基于会话上下文直接回复，未触发数据库或外部工具。',
    tone: 'neutral',
  },
};

const VALID_SQL_SOURCES = new Set<RouteLayer>([
  'verified_query',
  'metric_layer',
  'semantic_layer',
  'text_to_sql',
]);

const ML_TOOLS = new Set([
  'predict_sales',
  'customer_segmentation',
  'return_prediction',
  'feature_importance',
]);

const DIAGNOSIS_TOOLS = new Set(['diagnose_gmv', 'diagnose_returns']);

const TONE_TO_BADGE_VARIANT: Record<RouteLayerMeta['tone'], NonNullable<BadgeProps['variant']>> = {
  success: 'success',
  info: 'info',
  accent: 'default',
  purple: 'purple',
  cyan: 'cyan',
  warning: 'warning',
  neutral: 'neutral',
};

export function routeToneToBadgeVariant(
  tone: RouteLayerMeta['tone']
): NonNullable<BadgeProps['variant']> {
  return TONE_TO_BADGE_VARIANT[tone] ?? 'neutral';
}

export function getRouteLayerMeta(layer?: RouteLayer | null): RouteLayerMeta {
  if (layer && layer in ROUTE_LAYER_META) {
    return ROUTE_LAYER_META[layer];
  }
  return ROUTE_LAYER_META.direct_llm;
}

/**
 * Derive route_layer from persisted tool_trace when loading historical messages
 * (messages table stores tool_trace_json without needing a DB schema migration).
 * Aligned with backend `_resolve_route_summary` in `app/core/agent.py`.
 */
export function deriveRouteLayerFromTrace(
  trace?: ToolTraceEntry[] | null,
  shortCircuited?: boolean
): RouteLayer {
  if (shortCircuited) return 'rag_insufficient';
  const items = trace ?? [];
  if (items.length === 0) return 'direct_llm';

  // Prefer the last non-error query_ecommerce_database entry with a valid source;
  // fall back to the last entry with a valid source if all matching entries errored.
  let fallbackSource: RouteLayer | null = null;
  for (let i = items.length - 1; i >= 0; i -= 1) {
    const item = items[i];
    if (
      item.tool === 'query_ecommerce_database' &&
      item.source &&
      VALID_SQL_SOURCES.has(item.source as RouteLayer)
    ) {
      const sourceLayer = item.source as RouteLayer;
      if (item.status !== 'error') {
        return sourceLayer;
      }
      if (!fallbackSource) {
        fallbackSource = sourceLayer;
      }
    }
  }
  if (fallbackSource) return fallbackSource;

  if (items.some((i) => i.tool && DIAGNOSIS_TOOLS.has(i.tool))) return 'diagnosis';
  if (
    items.some(
      (i) =>
        i.tool === 'search_metric_knowledge' &&
        (i.status === 'insufficient_evidence' || i.status === 'insufficient_knowledge')
    )
  ) {
    return 'rag_insufficient';
  }
  if (items.some((i) => i.tool === 'search_metric_knowledge')) return 'rag';
  if (items.some((i) => i.tool && ML_TOOLS.has(i.tool))) return 'ml_tool';
  if (items.some((i) => Boolean(i.sql))) {
    return 'text_to_sql';
  }
  return 'direct_llm';
}

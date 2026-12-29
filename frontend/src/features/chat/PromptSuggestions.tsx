import { Sparkles } from 'lucide-react';
import type { SchemaPack } from '@/api/types';
import { Badge } from '@/components/ui';
import { cn } from '@/lib/cn';

export interface PromptSuggestionItem {
  category: string;
  title: string;
  prompt: string;
}

const SUGGESTIONS_BY_PACK: Record<'builtin' | 'olist' | 'custom', PromptSuggestionItem[]> = {
  builtin: [
    {
      category: '受控指标',
      title: '有效订单 GMV',
      prompt: '有效订单的总 GMV 是多少？',
    },
    {
      category: '维度聚合',
      title: '品类销售排行',
      prompt: '按商品品类统计销售额和订单量 Top 5',
    },
    {
      category: '四步诊断',
      title: 'GMV 波动归因',
      prompt: '请诊断近期GMV变化原因',
    },
    {
      category: '退货分析',
      title: '退货率异常排查',
      prompt: '请诊断各品类退货率异常原因',
    },
    {
      category: '客户分群',
      title: 'RFM 客户价值分层',
      prompt: '分析客户 RFM 分群分布与核心特征',
    },
    {
      category: '知识检索',
      title: '指标口径查询',
      prompt: 'GMV 和净销售额的统计口径有什么区别？',
    },
  ],
  olist: [
    {
      category: '受控指标',
      title: 'Olist 有效 GMV',
      prompt: 'Olist 已送达有效订单的总 GMV 是多少？',
    },
    {
      category: '地域分布',
      title: '巴西各州销售排行',
      prompt: '按州（state）统计销售额和订单数 Top 10',
    },
    {
      category: '品类洞察',
      title: '商品品类营收贡献',
      prompt: '统计各类别商品的销售额和销量排行',
    },
    {
      category: '四步诊断',
      title: 'GMV 变化诊断',
      prompt: '请诊断近期 GMV 变化趋势与核心驱动因素',
    },
    {
      category: '客户分群',
      title: 'RFM 客户分层',
      prompt: '对当前数据集客户做 RFM 价值分群分析',
    },
  ],
  custom: [
    {
      category: '受控指标',
      title: '核心经营汇总',
      prompt: '统计当前数据集的总销售额、订单数与客单价',
    },
    {
      category: '趋势分析',
      title: '月度营收趋势',
      prompt: '按月统计销售额与订单量变化趋势',
    },
    {
      category: '维度排行',
      title: '热销品类 Top 10',
      prompt: '按品类统计销售额和订单量 Top 10',
    },
    {
      category: '四步诊断',
      title: '销售额波动归因',
      prompt: '请诊断近期销售额波动的主要原因',
    },
    {
      category: '知识检索',
      title: '指标口径说明',
      prompt: '说明订单金额与客单价的统计口径',
    },
  ],
};

function resolvePackKey(pack?: SchemaPack | null): 'builtin' | 'olist' | 'custom' {
  if (pack === 'olist') return 'olist';
  if (pack === 'custom') return 'custom';
  return 'builtin';
}

export interface PromptSuggestionsProps {
  schemaPack?: SchemaPack | null;
  onSelectPrompt: (prompt: string) => void;
  compact?: boolean;
  className?: string;
}

export function PromptSuggestions({
  schemaPack,
  onSelectPrompt,
  compact = false,
  className,
}: PromptSuggestionsProps) {
  const packKey = resolvePackKey(schemaPack);
  const items = SUGGESTIONS_BY_PACK[packKey];

  if (compact) {
    return (
      <div className={cn('flex flex-wrap items-center gap-1.5', className)}>
        <span className="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--text-muted)] mr-1">
          <Sparkles className="h-3 w-3 text-[var(--accent)]" />
          推荐问题：
        </span>
        {items.map((item) => (
          <button
            key={item.prompt}
            type="button"
            onClick={() => onSelectPrompt(item.prompt)}
            className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1 text-xs text-[var(--text-secondary)] transition-colors hover:border-[var(--accent)]/50 hover:bg-[var(--accent-soft)] hover:text-[var(--accent)] cursor-pointer"
          >
            <span>{item.title}</span>
          </button>
        ))}
      </div>
    );
  }

  return (
    <div className={cn('mx-auto w-full max-w-2xl py-6', className)}>
      <div className="mb-4 text-center">
        <div className="mx-auto mb-2.5 flex h-10 w-10 items-center justify-center rounded-full bg-[var(--accent-soft)] text-[var(--accent)]">
          <Sparkles className="h-5 w-5" />
        </div>
        <h3 className="text-sm font-semibold text-[var(--text-primary)]">
          开始智能问数与归因诊断
        </h3>
        <p className="mt-1 text-xs text-[var(--text-muted)]">
          点击下方示例填入输入框，按 Enter 发送；系统自动路由至受控指标层、语义层、只读 SQL 或诊断工作流。
        </p>
      </div>

      <div className="grid gap-2.5 sm:grid-cols-2">
        {items.map((item) => (
          <button
            key={item.prompt}
            type="button"
            onClick={() => onSelectPrompt(item.prompt)}
            className="group flex flex-col items-start gap-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5 text-left transition-all hover:border-[var(--accent)]/50 hover:bg-[var(--bg-elevated)]/60 cursor-pointer"
          >
            <div className="flex w-full items-center justify-between gap-2">
              <span className="text-xs font-semibold text-[var(--text-primary)] group-hover:text-[var(--accent)]">
                {item.title}
              </span>
              <Badge variant="neutral" className="px-1.5 py-0 text-[10px]">
                {item.category}
              </Badge>
            </div>
            <span className="line-clamp-2 text-xs text-[var(--text-muted)]">
              {item.prompt}
            </span>
          </button>
        ))}
      </div>
    </div>
  );
}

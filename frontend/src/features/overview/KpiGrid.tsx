import { Link } from 'react-router-dom';
import {
  ShoppingCart,
  TrendingUp,
  Users,
  Layers,
  RotateCcw,
  Wallet,
  Sparkles,
} from 'lucide-react';
import type { DashboardKpi } from '@/api';
import { Card, CardContent } from '@/components/ui';
import { cn } from '@/lib/cn';

const KPI_SLOT_ORDER = [
  'orders',
  'sales',
  'customers',
  'categories',
  'return_rate',
  'profit',
] as const;

type KpiSlot = (typeof KPI_SLOT_ORDER)[number];

const KPI_FALLBACK_META: Record<
  KpiSlot,
  { label: string; note: string; icon: typeof ShoppingCart }
> = {
  orders: { label: '总订单', note: '累计成交订单', icon: ShoppingCart },
  sales: { label: '总销售额', note: '累计成交金额', icon: TrendingUp },
  customers: { label: '客户数', note: '有交易客户', icon: Users },
  categories: { label: '品类数', note: '在售商品品类', icon: Layers },
  return_rate: { label: '退货率', note: '整体退货比例', icon: RotateCcw },
  profit: { label: '总利润', note: '累计毛利', icon: Wallet },
};

const KPI_DIAGNOSIS_ACTION: Partial<
  Record<KpiSlot, { label: string; prompt: string }>
> = {
  sales: {
    label: 'GMV 诊断',
    prompt: '请诊断近期GMV变化原因',
  },
  return_rate: {
    label: '退货诊断',
    prompt: '请诊断各品类退货率异常原因',
  },
};

export interface KpiGridProps {
  kpis?: DashboardKpi[];
  filterSummary?: string;
}

export function KpiGrid({ kpis = [], filterSummary }: KpiGridProps) {
  const bySlot = new Map<string, DashboardKpi>();
  for (const item of kpis) {
    if (item && item.slot) {
      bySlot.set(item.slot, item);
    }
  }

  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
      {KPI_SLOT_ORDER.map((slot) => {
        const meta = KPI_FALLBACK_META[slot];
        const kpi = bySlot.get(slot);
        const Icon = meta.icon;
        const diagnosis = KPI_DIAGNOSIS_ACTION[slot];
        const label = kpi?.label || meta.label;
        const value = kpi?.value || '—';
        const note = kpi?.note || meta.note;
        const isPrimary = slot === 'sales';

        const promptText = diagnosis
          ? filterSummary
            ? `${diagnosis.prompt}（当前筛选：${filterSummary}）`
            : diagnosis.prompt
          : '';

        return (
          <Card
            key={slot}
            className={cn(
              'flex flex-col justify-between transition-colors hover:border-[var(--border-strong)]',
              isPrimary && 'border-t-2 border-t-[var(--accent)]'
            )}
          >
            <CardContent className="flex h-full flex-col justify-between gap-3 p-4">
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-medium text-[var(--text-muted)]">
                    {label}
                  </span>
                  <span className="flex h-6 w-6 items-center justify-center rounded-md bg-[var(--bg-elevated)] text-[var(--text-muted)]">
                    <Icon className="h-3.5 w-3.5" />
                  </span>
                </div>

                <div
                  className="tabular-nums truncate text-xl font-bold tracking-tight text-[var(--text-primary)]"
                  title={value}
                >
                  {value}
                </div>

                <p className="truncate text-xs text-[var(--text-muted)]" title={note}>
                  {note}
                </p>
              </div>

              {diagnosis && (
                <div className="pt-1">
                  <Link
                    to={`/chat?q=${encodeURIComponent(promptText)}`}
                    className="inline-flex h-7 items-center gap-1 rounded-md border border-[var(--accent)]/30 bg-[var(--accent-soft)] px-2.5 text-xs font-medium text-[var(--accent)] transition-colors hover:bg-[var(--accent)] hover:text-[var(--accent-foreground)]"
                  >
                    <Sparkles className="h-3 w-3" />
                    {diagnosis.label}
                  </Link>
                </div>
              )}
            </CardContent>
          </Card>
        );
      })}
    </div>
  );
}

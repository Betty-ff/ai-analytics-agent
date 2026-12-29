import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Maximize2, Sparkles } from 'lucide-react';
import { useTheme } from '@/app/ThemeContext';
import { EChartBox } from '@/components/charts/EChartBox';
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui';
import { cn } from '@/lib/cn';

export function extractChartEmptyText(
  option: Record<string, unknown> | null | undefined,
  fallback = '当前数据集暂不支持该图表或暂无数据'
): string {
  if (!option || typeof option !== 'object') return fallback;
  const graphic = (option as { graphic?: unknown }).graphic;
  if (Array.isArray(graphic) && graphic.length > 0) {
    const first = graphic[0] as { style?: { text?: unknown } } | undefined;
    const text = first?.style?.text;
    if (typeof text === 'string' && text.trim()) {
      return text.trim();
    }
  }
  return fallback;
}

function adaptAxisForDark(axis: unknown): unknown {
  if (Array.isArray(axis)) return axis.map(adaptAxisForDark);
  if (!axis || typeof axis !== 'object') return axis;
  const a = { ...(axis as Record<string, unknown>) };
  if (a.axisLine && typeof a.axisLine === 'object') {
    const line = { ...(a.axisLine as Record<string, unknown>) };
    if (line.lineStyle && typeof line.lineStyle === 'object') {
      line.lineStyle = { ...(line.lineStyle as Record<string, unknown>), color: '#334155' };
    }
    a.axisLine = line;
  }
  if (a.axisLabel && typeof a.axisLabel === 'object') {
    a.axisLabel = { ...(a.axisLabel as Record<string, unknown>), color: '#94a3b8' };
  }
  if (a.splitLine && typeof a.splitLine === 'object') {
    const split = { ...(a.splitLine as Record<string, unknown>) };
    if (split.lineStyle && typeof split.lineStyle === 'object') {
      split.lineStyle = { ...(split.lineStyle as Record<string, unknown>), color: '#1e293b' };
    }
    a.splitLine = split;
  }
  if (a.nameTextStyle && typeof a.nameTextStyle === 'object') {
    a.nameTextStyle = { ...(a.nameTextStyle as Record<string, unknown>), color: '#94a3b8' };
  }
  return a;
}

function adaptOptionForTheme(
  option: Record<string, unknown> | null | undefined,
  theme: 'light' | 'dark'
): Record<string, unknown> | null | undefined {
  if (!option || theme !== 'dark') return option;
  const cloned: Record<string, unknown> = { ...option };

  if (cloned.tooltip && typeof cloned.tooltip === 'object') {
    const tip = { ...(cloned.tooltip as Record<string, unknown>) };
    if (tip.backgroundColor === '#ffffff') {
      tip.backgroundColor = '#1e293b';
      tip.borderColor = '#334155';
      if (tip.textStyle && typeof tip.textStyle === 'object') {
        tip.textStyle = { ...(tip.textStyle as Record<string, unknown>), color: '#f8fafc' };
      }
    }
    cloned.tooltip = tip;
  }

  if (cloned.legend && typeof cloned.legend === 'object') {
    const legend = { ...(cloned.legend as Record<string, unknown>) };
    if (legend.textStyle && typeof legend.textStyle === 'object') {
      legend.textStyle = { ...(legend.textStyle as Record<string, unknown>), color: '#cbd5e1' };
    }
    cloned.legend = legend;
  }

  if ('xAxis' in cloned) cloned.xAxis = adaptAxisForDark(cloned.xAxis);
  if ('yAxis' in cloned) cloned.yAxis = adaptAxisForDark(cloned.yAxis);

  if (Array.isArray(cloned.series)) {
    cloned.series = cloned.series.map((s) => {
      if (!s || typeof s !== 'object') return s;
      const item = { ...(s as Record<string, unknown>) };
      if (item.type === 'pie' && item.itemStyle && typeof item.itemStyle === 'object') {
        const is = { ...(item.itemStyle as Record<string, unknown>) };
        if (is.borderColor === '#ffffff') {
          is.borderColor = '#111827';
        }
        item.itemStyle = is;
      }
      if (item.emphasis && typeof item.emphasis === 'object') {
        const emp = { ...(item.emphasis as Record<string, unknown>) };
        if (emp.label && typeof emp.label === 'object') {
          const lbl = { ...(emp.label as Record<string, unknown>) };
          if (lbl.color === '#0f172a') lbl.color = '#f8fafc';
          emp.label = lbl;
        }
        item.emphasis = emp;
      }
      if (item.label && typeof item.label === 'object') {
        const lbl = { ...(item.label as Record<string, unknown>) };
        if (lbl.color === '#64748b') lbl.color = '#94a3b8';
        item.label = lbl;
      }
      return item;
    });
  }

  return cloned;
}

export interface ChartCardProps {
  title: string;
  description?: string;
  option: Record<string, unknown> | null | undefined;
  defaultEmptyText?: string;
  scopeLabel?: string;
  scopeVariant?: 'default' | 'neutral' | 'info' | 'outline';
  filterSummary?: string;
  aiTopic?: string;
  height?: number;
  className?: string;
}

export function ChartCard({
  title,
  description,
  option,
  defaultEmptyText = '当前数据集暂不支持该图表或暂无数据',
  scopeLabel,
  scopeVariant = 'neutral',
  filterSummary,
  aiTopic,
  height = 290,
  className,
}: ChartCardProps) {
  const [fullscreenOpen, setFullscreenOpen] = useState(false);
  const { theme } = useTheme();

  const emptyText = useMemo(
    () => extractChartEmptyText(option, defaultEmptyText),
    [option, defaultEmptyText]
  );

  const themedOption = useMemo(
    () => adaptOptionForTheme(option, theme),
    [option, theme]
  );

  const topic = aiTopic || title;
  const aiQuestion = filterSummary
    ? `请结合当前筛选条件（${filterSummary}），分析「${topic}」的核心表现与波动原因`
    : `请分析「${topic}」的核心表现、结构特征与异常原因`;
  const chatHref = `/chat?q=${encodeURIComponent(aiQuestion)}`;

  return (
    <>
      <Card className={cn('flex flex-col', className)}>
        <CardHeader className="flex flex-row items-start justify-between gap-3 space-y-0 pb-3">
          <div className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <CardTitle className="text-sm font-semibold">{title}</CardTitle>
              {scopeLabel && (
                <Badge variant={scopeVariant} className="text-[11px]">
                  {scopeLabel}
                </Badge>
              )}
            </div>
            {description && (
              <p className="text-xs text-[var(--text-muted)]">{description}</p>
            )}
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            <Link
              to={chatHref}
              className="inline-flex h-7 items-center gap-1 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2 text-xs font-medium text-[var(--text-secondary)] transition-colors hover:border-[var(--accent)]/40 hover:bg-[var(--accent-soft)] hover:text-[var(--accent)]"
              title={`就「${title}」向 AI 提问`}
            >
              <Sparkles className="h-3 w-3" />
              问 AI
            </Link>
            <Button
              variant="ghost"
              size="icon"
              onClick={() => setFullscreenOpen(true)}
              aria-label={`全屏查看 ${title}`}
              title="全屏查看"
              className="h-7 w-7 text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            >
              <Maximize2 className="h-3.5 w-3.5" />
            </Button>
          </div>
        </CardHeader>

        <CardContent className="flex-1 pt-0">
          <EChartBox option={themedOption} height={height} emptyText={emptyText} />
        </CardContent>
      </Card>

      <Dialog open={fullscreenOpen} onOpenChange={setFullscreenOpen}>
        <DialogContent className="max-w-5xl">
          <DialogHeader>
            <div className="flex flex-wrap items-center gap-2">
              <DialogTitle>{title}</DialogTitle>
              {scopeLabel && (
                <Badge variant={scopeVariant} className="text-[11px]">
                  {scopeLabel}
                </Badge>
              )}
            </div>
            <DialogDescription>
              {description || '全屏交互式图表预览'}
              {filterSummary ? ` · 当前筛选：${filterSummary}` : ''}
            </DialogDescription>
          </DialogHeader>

          <div className="mt-3">
            <EChartBox option={themedOption} height={480} emptyText={emptyText} />
          </div>

          <DialogFooter>
            <Link
              to={chatHref}
              onClick={() => setFullscreenOpen(false)}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-[var(--accent)]/30 bg-[var(--accent-soft)] px-3.5 text-sm font-medium text-[var(--accent)] transition-colors hover:bg-[var(--accent)] hover:text-[var(--accent-foreground)]"
            >
              <Sparkles className="h-4 w-4" />
              带着当前条件问 AI
            </Link>
            <Button variant="outline" onClick={() => setFullscreenOpen(false)}>
              关闭
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

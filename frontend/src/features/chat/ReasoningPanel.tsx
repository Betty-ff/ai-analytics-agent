import * as React from 'react';
import {
  Check,
  ChevronDown,
  Code2,
  Copy,
  Cpu,
  GitBranch,
  Wrench,
} from 'lucide-react';
import { toast } from 'sonner';
import type { RouteDetail, RouteLayer, ToolTraceEntry } from '@/api/types';
import {
  Badge,
  Button,
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from '@/components/ui';
import { cn } from '@/lib/cn';
import {
  deriveRouteLayerFromTrace,
  getRouteLayerMeta,
  routeToneToBadgeVariant,
} from '@/lib/routeLabels';

export interface ReasoningPanelProps {
  routeLayer?: RouteLayer | null;
  routeDetail?: RouteDetail | null;
  routerSource?: string | null;
  sqlUsed?: string | null;
  toolTrace?: ToolTraceEntry[] | null;
  shortCircuited?: boolean;
  className?: string;
}

const ROUTER_SOURCE_LABELS: Record<string, string> = {
  rule: '规则路由',
  rules: '规则路由',
  llm: 'LLM 意图路由',
  hybrid: '混合意图路由',
  fallback: '兜底路由',
  default: '默认路由',
};

function formatRouterSource(source?: string | null): string | null {
  if (!source) return null;
  return ROUTER_SOURCE_LABELS[source] ?? source;
}

export function ReasoningPanel({
  routeLayer,
  routeDetail,
  routerSource,
  sqlUsed,
  toolTrace,
  shortCircuited,
  className,
}: ReasoningPanelProps) {
  const [open, setOpen] = React.useState(false);
  const [copied, setCopied] = React.useState(false);

  const trace = React.useMemo(() => toolTrace ?? [], [toolTrace]);
  const resolvedLayer = routeLayer ?? deriveRouteLayerFromTrace(trace, shortCircuited);
  const meta = getRouteLayerMeta(resolvedLayer);

  const effectiveSql = React.useMemo(() => {
    if (sqlUsed && sqlUsed.trim()) return sqlUsed.trim();
    for (let i = trace.length - 1; i >= 0; i -= 1) {
      if (trace[i]?.sql && String(trace[i].sql).trim()) {
        return String(trace[i].sql).trim();
      }
    }
    return '';
  }, [sqlUsed, trace]);

  const metricInfo = React.useMemo(() => {
    if (routeDetail?.metric_id || routeDetail?.metric_name) {
      return {
        id: routeDetail.metric_id ?? null,
        name: routeDetail.metric_name ?? null,
      };
    }
    for (let i = trace.length - 1; i >= 0; i -= 1) {
      const entry = trace[i];
      if (entry?.metric_id || entry?.metric_name) {
        return {
          id: entry.metric_id ?? null,
          name: entry.metric_name ?? null,
        };
      }
    }
    return { id: null, name: null };
  }, [routeDetail, trace]);

  const toolsUsed = React.useMemo(() => {
    if (routeDetail?.tools_used && routeDetail.tools_used.length > 0) {
      return routeDetail.tools_used;
    }
    const seen = new Set<string>();
    const list: string[] = [];
    for (const item of trace) {
      if (item.tool && !seen.has(item.tool)) {
        seen.add(item.tool);
        list.push(item.tool);
      }
    }
    return list;
  }, [routeDetail, trace]);

  const effectiveRouterSource = formatRouterSource(
    routeDetail?.router_source ?? routerSource
  );

  const handleCopySql = async () => {
    if (!effectiveSql) return;
    try {
      await navigator.clipboard.writeText(effectiveSql);
      setCopied(true);
      toast.success('已复制 SQL 到剪贴板');
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      toast.error('复制失败，请手动选中 SQL 复制');
    }
  };

  return (
    <Collapsible
      open={open}
      onOpenChange={setOpen}
      className={cn(
        'mt-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)]/55',
        className
      )}
    >
      <CollapsibleTrigger asChild>
        <button
          type="button"
          className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-xs transition-colors hover:bg-[var(--bg-elevated)] rounded-lg cursor-pointer"
        >
          <div className="flex min-w-0 flex-wrap items-center gap-1.5">
            <Cpu className="h-3.5 w-3.5 shrink-0 text-[var(--text-muted)]" />
            <span className="font-medium text-[var(--text-secondary)]">推理过程</span>
            <Badge
              variant={routeToneToBadgeVariant(meta.tone)}
              className="px-2 py-0 text-[10px]"
            >
              {meta.shortLabel}
            </Badge>
            {(metricInfo.name || metricInfo.id) && (
              <Badge variant="outline" className="max-w-[180px] truncate px-1.5 py-0 text-[10px]">
                {metricInfo.name || metricInfo.id}
              </Badge>
            )}
            {effectiveSql && (
              <Badge variant="neutral" className="px-1.5 py-0 text-[10px]">
                <Code2 className="h-2.5 w-2.5" />
                SQL
              </Badge>
            )}
            {trace.length > 0 && (
              <span className="text-[11px] text-[var(--text-muted)] tabular-nums">
                · {trace.length} 步调用
              </span>
            )}
          </div>
          <ChevronDown
            className={cn(
              'h-3.5 w-3.5 shrink-0 text-[var(--text-muted)] transition-transform duration-150',
              open && 'rotate-180'
            )}
          />
        </button>
      </CollapsibleTrigger>

      <CollapsibleContent className="border-t border-[var(--border-subtle)] px-3 py-3 space-y-3">
        {/* 路由摘要 */}
        <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-[var(--text-primary)]">
              <GitBranch className="h-3.5 w-3.5 text-[var(--accent)]" />
              <span>路由决策：{meta.label}</span>
            </div>
            {effectiveRouterSource && (
              <Badge variant="outline" className="text-[10px]">
                路由器：{effectiveRouterSource}
              </Badge>
            )}
          </div>
          <p className="text-xs text-[var(--text-muted)]">{meta.description}</p>

          {(metricInfo.id || metricInfo.name || toolsUsed.length > 0) && (
            <div className="flex flex-wrap items-center gap-2 pt-1 text-[11px] text-[var(--text-secondary)]">
              {(metricInfo.name || metricInfo.id) && (
                <span className="inline-flex items-center gap-1 rounded-md bg-[var(--bg-elevated)] px-2 py-0.5">
                  <span className="text-[var(--text-muted)]">命中指标:</span>
                  <span className="font-medium text-[var(--text-primary)]">
                    {metricInfo.name || '—'}
                  </span>
                  {metricInfo.id && (
                    <code className="text-[10px] text-[var(--text-muted)]">
                      ({metricInfo.id})
                    </code>
                  )}
                </span>
              )}
              {toolsUsed.length > 0 && (
                <div className="flex flex-wrap items-center gap-1">
                  <span className="text-[var(--text-muted)]">调用工具:</span>
                  {toolsUsed.map((tool) => (
                    <Badge key={tool} variant="neutral" className="px-1.5 py-0 text-[10px] font-mono">
                      {tool}
                    </Badge>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>

        {/* 只读 SQL 代码块 */}
        {effectiveSql && (
          <div className="overflow-hidden rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
            <div className="flex items-center justify-between border-b border-[var(--border-subtle)] bg-[var(--bg-elevated)]/60 px-3 py-1.5">
              <span className="inline-flex items-center gap-1.5 text-[11px] font-medium text-[var(--text-secondary)]">
                <Code2 className="h-3.5 w-3.5 text-[var(--accent)]" />
                执行的只读 SQL
              </span>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => void handleCopySql()}
                className="h-6 gap-1 px-2 text-[11px]"
              >
                {copied ? (
                  <>
                    <Check className="h-3 w-3 text-[var(--success)]" />
                    已复制
                  </>
                ) : (
                  <>
                    <Copy className="h-3 w-3" />
                    复制 SQL
                  </>
                )}
              </Button>
            </div>
            <pre className="max-h-60 overflow-x-auto p-3 text-xs leading-relaxed text-[var(--text-primary)]">
              <code>{effectiveSql}</code>
            </pre>
          </div>
        )}

        {/* Tool Trace 工具调用明细 */}
        {trace.length > 0 && (
          <div className="space-y-1.5">
            <div className="flex items-center gap-1.5 text-[11px] font-medium text-[var(--text-secondary)]">
              <Wrench className="h-3.5 w-3.5 text-[var(--text-muted)]" />
              <span>工具调用链（{trace.length} 步）</span>
            </div>
            <div className="space-y-1.5">
              {trace.map((step, idx) => (
                <div
                  key={`${step.tool ?? 'step'}-${idx}`}
                  className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5 space-y-1.5"
                >
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="inline-flex h-4 min-w-4 items-center justify-center rounded bg-[var(--bg-elevated)] px-1 text-[10px] font-semibold text-[var(--text-secondary)] tabular-nums">
                      #{idx + 1}
                    </span>
                    <span className="font-mono text-xs font-medium text-[var(--text-primary)]">
                      {step.tool || 'tool'}
                    </span>
                    {step.source && (
                      <Badge variant="info" className="px-1.5 py-0 text-[10px]">
                        {step.source}
                      </Badge>
                    )}
                    {step.status && (
                      <Badge
                        variant={step.status === 'error' ? 'danger' : 'success'}
                        className="px-1.5 py-0 text-[10px]"
                      >
                        {step.status}
                      </Badge>
                    )}
                    {(step.metric_name || step.metric_id) && (
                      <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
                        {step.metric_name || step.metric_id}
                      </Badge>
                    )}
                  </div>
                  {step.preview && (
                    <div className="rounded bg-[var(--bg-elevated)]/60 px-2.5 py-1.5 text-[11px] leading-relaxed text-[var(--text-secondary)] break-words whitespace-pre-wrap">
                      {step.preview}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}
      </CollapsibleContent>
    </Collapsible>
  );
}

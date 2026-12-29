import * as React from 'react';
import { useQuery } from '@tanstack/react-query';
import { AlertCircle, CheckSquare, RotateCcw, Sparkles } from 'lucide-react';
import { ApiError, queryKeys, reportsApi, type ReportSectionDef } from '@/api';
import { ErrorBanner } from '@/components/feedback';
import { Badge, Button, Checkbox, Skeleton } from '@/components/ui';

export interface SectionSelectorProps {
  value: string[];
  onChange: (keys: string[]) => void;
  disabled?: boolean;
  onSectionsLoaded?: (sections: ReportSectionDef[]) => void;
}

export function getSectionTitle(section: ReportSectionDef): string {
  const extended = section as ReportSectionDef & { label?: string };
  return extended.label || section.title || section.key;
}

export function SectionSelector({
  value,
  onChange,
  disabled = false,
  onSectionsLoaded,
}: SectionSelectorProps) {
  const hasInitializedRef = React.useRef(false);

  const sectionsQuery = useQuery({
    queryKey: queryKeys.reports.sections,
    queryFn: async () => (await reportsApi.listSections()).sections,
    staleTime: 5 * 60_000,
  });

  const sections = React.useMemo(() => sectionsQuery.data ?? [], [sectionsQuery.data]);

  React.useEffect(() => {
    if (sections.length === 0) return;
    onSectionsLoaded?.(sections);
    if (!hasInitializedRef.current) {
      hasInitializedRef.current = true;
      const defaultKeys = sections
        .filter((s) => s.default !== false)
        .map((s) => s.key);
      onChange(defaultKeys.length > 0 ? defaultKeys : sections.map((s) => s.key));
    }
  }, [sections, onChange, onSectionsLoaded]);

  const selectedSet = React.useMemo(() => new Set(value), [value]);

  const handleToggle = (key: string) => {
    if (disabled) return;
    if (selectedSet.has(key)) {
      onChange(value.filter((item) => item !== key));
    } else {
      onChange([...value, key]);
    }
  };

  const handleSelectAll = () => {
    if (disabled) return;
    onChange(sections.map((s) => s.key));
  };

  const handleSelectDefault = () => {
    if (disabled) return;
    const defaultKeys = sections.filter((s) => s.default !== false).map((s) => s.key);
    onChange(defaultKeys);
  };

  const handleInvert = () => {
    if (disabled) return;
    onChange(sections.filter((s) => !selectedSet.has(s.key)).map((s) => s.key));
  };

  if (sectionsQuery.isLoading) {
    return (
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <Skeleton className="h-4 w-32" />
          <Skeleton className="h-7 w-44" />
        </div>
        <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 6 }).map((_, idx) => (
            <Skeleton key={idx} className="h-14 w-full rounded-lg" />
          ))}
        </div>
      </div>
    );
  }

  if (sectionsQuery.isError) {
    const message =
      sectionsQuery.error instanceof ApiError
        ? sectionsQuery.error.detail
        : '无法加载报告章节配置，请重试';
    return (
      <ErrorBanner
        title="报告章节加载失败"
        message={message}
        onRetry={() => void sectionsQuery.refetch()}
      />
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="text-xs font-semibold text-[var(--text-secondary)]">
            报告章节组合
          </span>
          <Badge variant={value.length > 0 ? 'neutral' : 'danger'} className="tabular-nums">
            已选 {value.length} / {sections.length} 项
          </Badge>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={disabled || sections.length === 0}
            onClick={handleSelectAll}
          >
            <CheckSquare className="h-3.5 w-3.5" />
            全选
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={disabled || sections.length === 0}
            onClick={handleSelectDefault}
          >
            <Sparkles className="h-3.5 w-3.5" />
            仅选默认
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={disabled || sections.length === 0}
            onClick={handleInvert}
          >
            <RotateCcw className="h-3.5 w-3.5" />
            反选
          </Button>
        </div>
      </div>

      <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
        {sections.map((section) => {
          const checked = selectedSet.has(section.key);
          const title = getSectionTitle(section);
          const isDefault = section.default !== false;

          return (
            <label
              key={section.key}
              className={`flex cursor-pointer items-start gap-2.5 rounded-lg border p-3 transition-colors ${
                disabled ? 'cursor-not-allowed opacity-60' : ''
              } ${
                checked
                  ? 'border-[var(--accent)] bg-[var(--accent-soft)]/45'
                  : 'border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 hover:border-[var(--border-strong)]'
              }`}
            >
              <Checkbox
                checked={checked}
                disabled={disabled}
                onCheckedChange={() => handleToggle(section.key)}
                className="mt-0.5"
              />
              <div className="min-w-0 flex-1 space-y-0.5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-sm font-medium text-[var(--text-primary)]">
                    {title}
                  </span>
                  {isDefault && (
                    <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
                      默认
                    </Badge>
                  )}
                </div>
                {section.description ? (
                  <p className="text-xs text-[var(--text-muted)]">{section.description}</p>
                ) : (
                  <p className="font-mono text-[11px] text-[var(--text-muted)]">{section.key}</p>
                )}
              </div>
            </label>
          );
        })}
      </div>

      {value.length === 0 && (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-lg border border-[var(--danger)]/30 bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)]"
        >
          <AlertCircle className="h-3.5 w-3.5 shrink-0" />
          请至少选择 1 个报告章节后方可提交生成任务。
        </div>
      )}
    </div>
  );
}

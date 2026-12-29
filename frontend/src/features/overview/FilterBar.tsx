import { useQuery } from '@tanstack/react-query';
import { Filter, RotateCcw } from 'lucide-react';
import { overviewApi, queryKeys, type OverviewFilterOptions, type TimeGrain } from '@/api';
import {
  Button,
  Card,
  CardContent,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui';

export const ALL_FILTER_SENTINEL = '__all__';

export interface OverviewFiltersState {
  time_grain: TimeGrain;
  date_from: string;
  date_to: string;
  category: string;
  region: string;
  channel: string;
}

export const DEFAULT_OVERVIEW_FILTERS: OverviewFiltersState = {
  time_grain: 'month',
  date_from: '',
  date_to: '',
  category: '',
  region: '',
  channel: '',
};

export const TIME_GRAIN_LABELS: Record<TimeGrain, string> = {
  day: '按日',
  week: '按周',
  month: '按月',
  quarter: '按季',
};

export function hasActiveOverviewFilters(filters: OverviewFiltersState): boolean {
  return (
    filters.time_grain !== DEFAULT_OVERVIEW_FILTERS.time_grain ||
    Boolean(filters.date_from) ||
    Boolean(filters.date_to) ||
    Boolean(filters.category) ||
    Boolean(filters.region) ||
    Boolean(filters.channel)
  );
}

export function buildActiveFilterSummary(filters: OverviewFiltersState): string {
  const parts: string[] = [];
  if (filters.time_grain !== DEFAULT_OVERVIEW_FILTERS.time_grain) {
    parts.push(`粒度：${TIME_GRAIN_LABELS[filters.time_grain]}`);
  }
  if (filters.date_from || filters.date_to) {
    parts.push(`日期：${filters.date_from || '不限'} ~ ${filters.date_to || '不限'}`);
  }
  if (filters.category) parts.push(`品类：${filters.category}`);
  if (filters.region) parts.push(`地区：${filters.region}`);
  if (filters.channel) parts.push(`渠道：${filters.channel}`);
  return parts.join('；');
}

type BackendFilterOptions = OverviewFilterOptions & {
  date_from?: string | null;
  date_to?: string | null;
};

export interface FilterBarProps {
  datasetId: string;
  value: OverviewFiltersState;
  onChange: (next: OverviewFiltersState) => void;
  onReset: () => void;
}

export function FilterBar({ datasetId, value, onChange, onReset }: FilterBarProps) {
  const { data: filterOptions, isLoading } = useQuery({
    queryKey: queryKeys.overview.filters(datasetId),
    queryFn: () => overviewApi.getFilters(datasetId),
    enabled: Boolean(datasetId),
    staleTime: 60_000,
  });

  const raw = filterOptions as BackendFilterOptions | undefined;
  const dateMin = raw?.date_from ?? raw?.date_min ?? '';
  const dateMax = raw?.date_to ?? raw?.date_max ?? '';
  const categories = (raw?.categories ?? []).filter((item) => Boolean(item && item.trim()));
  const regions = (raw?.regions ?? []).filter((item) => Boolean(item && item.trim()));
  const channels = (raw?.channels ?? []).filter((item) => Boolean(item && item.trim()));

  const isFiltered = hasActiveOverviewFilters(value);
  const hasCategories = categories.length > 0;
  const hasRegions = regions.length > 0;
  const hasChannels = channels.length > 0;

  return (
    <Card>
      <CardContent className="p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Filter className="h-4 w-4 text-[var(--accent)]" />
            <span className="text-sm font-semibold text-[var(--text-primary)]">多维 OLAP 切片筛选</span>
            {(dateMin || dateMax) && (
              <span className="tabular-nums text-xs text-[var(--text-muted)]">
                可用区间：{dateMin || '—'} ~ {dateMax || '—'}
              </span>
            )}
          </div>
          <Button
            variant="ghost"
            size="sm"
            onClick={onReset}
            disabled={!isFiltered}
            className="h-8 gap-1.5 text-xs"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            重置筛选
          </Button>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-6">
          <div className="space-y-1">
            <label className="block text-xs font-medium text-[var(--text-muted)]">时间粒度</label>
            <Select
              value={value.time_grain}
              onValueChange={(next) =>
                onChange({ ...value, time_grain: next as TimeGrain })
              }
            >
              <SelectTrigger aria-label="时间粒度">
                <SelectValue placeholder="选择时间粒度" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="day">按日</SelectItem>
                <SelectItem value="week">按周</SelectItem>
                <SelectItem value="month">按月</SelectItem>
                <SelectItem value="quarter">按季</SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div className="space-y-1">
            <label className="block text-xs font-medium text-[var(--text-muted)]">开始日期</label>
            <Input
              type="date"
              aria-label="开始日期"
              className="tabular-nums"
              value={value.date_from}
              min={dateMin || undefined}
              max={value.date_to || dateMax || undefined}
              onChange={(e) => onChange({ ...value, date_from: e.target.value })}
            />
          </div>

          <div className="space-y-1">
            <label className="block text-xs font-medium text-[var(--text-muted)]">结束日期</label>
            <Input
              type="date"
              aria-label="结束日期"
              className="tabular-nums"
              value={value.date_to}
              min={value.date_from || dateMin || undefined}
              max={dateMax || undefined}
              onChange={(e) => onChange({ ...value, date_to: e.target.value })}
            />
          </div>

          <div className="space-y-1">
            <label className="block text-xs font-medium text-[var(--text-muted)]">商品品类</label>
            <Select
              value={value.category || ALL_FILTER_SENTINEL}
              disabled={isLoading || !hasCategories}
              onValueChange={(next) =>
                onChange({
                  ...value,
                  category: next === ALL_FILTER_SENTINEL ? '' : next,
                })
              }
            >
              <SelectTrigger aria-label="商品品类">
                <SelectValue placeholder={hasCategories ? '全部品类' : '暂无可选项'} />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ALL_FILTER_SENTINEL}>
                  {hasCategories ? '全部品类' : '暂无可选项'}
                </SelectItem>
                {categories.map((cat) => (
                  <SelectItem key={cat} value={cat}>
                    {cat}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="space-y-1">
            <label className="block text-xs font-medium text-[var(--text-muted)]">地区 / 城市</label>
            <Select
              value={value.region || ALL_FILTER_SENTINEL}
              disabled={isLoading || !hasRegions}
              onValueChange={(next) =>
                onChange({
                  ...value,
                  region: next === ALL_FILTER_SENTINEL ? '' : next,
                })
              }
            >
              <SelectTrigger aria-label="地区">
                <SelectValue placeholder={hasRegions ? '全部地区' : '暂无可选项'} />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ALL_FILTER_SENTINEL}>
                  {hasRegions ? '全部地区' : '暂无可选项'}
                </SelectItem>
                {regions.map((reg) => (
                  <SelectItem key={reg} value={reg}>
                    {reg}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          {hasChannels ? (
            <div className="space-y-1">
              <label className="block text-xs font-medium text-[var(--text-muted)]">渠道 / 支付</label>
              <Select
                value={value.channel || ALL_FILTER_SENTINEL}
                disabled={isLoading}
                onValueChange={(next) =>
                  onChange({
                    ...value,
                    channel: next === ALL_FILTER_SENTINEL ? '' : next,
                  })
                }
              >
                <SelectTrigger aria-label="渠道">
                  <SelectValue placeholder="全部渠道" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={ALL_FILTER_SENTINEL}>全部渠道</SelectItem>
                  {channels.map((ch) => (
                    <SelectItem key={ch} value={ch}>
                      {ch}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          ) : (
            <div className="space-y-1">
              <label className="block text-xs font-medium text-[var(--text-muted)]">渠道</label>
              <Select value={ALL_FILTER_SENTINEL} disabled>
                <SelectTrigger aria-label="渠道（当前数据集无该维度）">
                  <SelectValue placeholder="暂无可选项" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={ALL_FILTER_SENTINEL}>暂无可选项</SelectItem>
                </SelectContent>
              </Select>
            </div>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

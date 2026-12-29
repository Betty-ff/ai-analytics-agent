import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { BarChart3, FileText, RefreshCw, SlidersHorizontal } from 'lucide-react';
import {
  overviewApi,
  queryKeys,
  type OlapScenesResponse,
  type TimeGrain,
} from '@/api';
import { useDataset } from '@/app/DatasetContext';
import {
  EmptyState,
  ErrorBanner,
  PageHeader,
  PageSkeleton,
} from '@/components/feedback';
import { Badge, Button, Card, CardContent, Skeleton } from '@/components/ui';
import { formatCurrency, formatNumber } from '@/lib/format';
import { ChartCard } from './ChartCard';
import {
  buildActiveFilterSummary,
  DEFAULT_OVERVIEW_FILTERS,
  FilterBar,
  hasActiveOverviewFilters,
  TIME_GRAIN_LABELS,
  type OverviewFiltersState,
} from './FilterBar';
import { KpiGrid } from './KpiGrid';
import { OnboardingCard } from './OnboardingCard';

function buildSlicedTrendOption(
  trend: OlapScenesResponse['trend'] | undefined,
  grain: TimeGrain
): Record<string, unknown> {
  if (!trend || trend.length === 0) {
    return {
      series: [],
      graphic: [{ style: { text: '当前筛选条件下暂无销售趋势数据' } }],
    };
  }

  const periods = trend.map((row) => String(row[0] ?? ''));
  const orders = trend.map((row) => Number(row[1] ?? 0));
  const gmv = trend.map((row) => Number(row[2] ?? 0));

  return {
    tooltip: {
      trigger: 'axis',
      confine: true,
      axisPointer: { type: 'shadow' },
    },
    legend: {
      top: 0,
      right: 0,
      itemWidth: 10,
      itemHeight: 10,
    },
    grid: { left: 10, right: 14, top: 36, bottom: 10, containLabel: true },
    xAxis: {
      type: 'category',
      data: periods,
    },
    yAxis: [
      {
        type: 'value',
        name: `销售额（${TIME_GRAIN_LABELS[grain]}）`,
      },
      {
        type: 'value',
        name: '订单数',
        splitLine: { show: false },
      },
    ],
    series: [
      {
        name: '销售额',
        type: 'bar',
        data: gmv,
        barMaxWidth: 26,
        itemStyle: { borderRadius: [4, 4, 0, 0] },
      },
      {
        name: '订单数',
        type: 'line',
        yAxisIndex: 1,
        data: orders,
        smooth: true,
        symbol: 'circle',
        symbolSize: 5,
      },
    ],
  };
}

function buildSlicedCategoryPieOption(
  byCategory: OlapScenesResponse['by_category'] | undefined
): Record<string, unknown> {
  if (!byCategory || byCategory.length === 0) {
    return {
      series: [],
      graphic: [{ style: { text: '当前筛选条件下暂无品类占比数据' } }],
    };
  }

  const data = byCategory.slice(0, 12).map((row) => ({
    name: String(row[0] ?? '未分类'),
    value: Number(row[2] ?? 0),
  }));

  return {
    tooltip: {
      trigger: 'item',
      confine: true,
      formatter: '{b}<br/>¥{c} ({d}%)',
    },
    legend: {
      type: 'scroll',
      orient: 'vertical',
      right: 4,
      top: 'middle',
      itemWidth: 9,
      itemHeight: 9,
      icon: 'circle',
    },
    series: [
      {
        name: '品类销售额',
        type: 'pie',
        radius: ['46%', '70%'],
        center: ['36%', '50%'],
        avoidLabelOverlap: true,
        label: { show: false },
        itemStyle: { borderWidth: 2, borderRadius: 4 },
        data,
      },
    ],
  };
}

function buildSlicedRegionBarOption(
  byCity: OlapScenesResponse['by_city'] | undefined
): Record<string, unknown> {
  if (!byCity || byCity.length === 0) {
    return {
      series: [],
      graphic: [{ style: { text: '当前筛选条件下暂无地区销售数据' } }],
    };
  }

  const pairs = byCity
    .slice(0, 15)
    .map((row) => ({
      name: String(row[0] ?? '未知地区'),
      value: Number(row[2] ?? 0),
    }))
    .sort((a, b) => a.value - b.value);

  return {
    tooltip: {
      trigger: 'axis',
      confine: true,
      axisPointer: { type: 'shadow' },
    },
    grid: { left: 10, right: 24, top: 10, bottom: 10, containLabel: true },
    xAxis: { type: 'value' },
    yAxis: {
      type: 'category',
      data: pairs.map((p) => p.name),
    },
    series: [
      {
        name: '销售额',
        type: 'bar',
        data: pairs.map((p) => p.value),
        barMaxWidth: 16,
        itemStyle: { borderRadius: [0, 4, 4, 0] },
      },
    ],
  };
}

function buildSlicedReturnBarOption(
  byCatReturn: OlapScenesResponse['by_cat_return'] | undefined
): Record<string, unknown> | null {
  if (!byCatReturn || byCatReturn.length === 0) {
    return null;
  }

  const pairs = byCatReturn
    .map((row) => ({
      name: String(row[0] ?? '未分类'),
      rate: Number(row[3] ?? 0),
    }))
    .sort((a, b) => a.rate - b.rate);

  return {
    tooltip: {
      trigger: 'axis',
      confine: true,
      axisPointer: { type: 'shadow' },
      valueFormatter: (v: unknown) => `${v}%`,
    },
    grid: { left: 10, right: 32, top: 10, bottom: 10, containLabel: true },
    xAxis: {
      type: 'value',
      axisLabel: { formatter: '{value}%' },
    },
    yAxis: {
      type: 'category',
      data: pairs.map((p) => p.name),
    },
    series: [
      {
        name: '退货率 (%)',
        type: 'bar',
        barMaxWidth: 16,
        data: pairs.map((p) => ({
          value: p.rate,
          itemStyle: {
            color: p.rate >= 10 ? '#dc2626' : '#0f766e',
            borderRadius: [0, 4, 4, 0],
          },
        })),
      },
    ],
  };
}

export function OverviewPage() {
  const { activeDatasetId, activeDataset, isLoading: datasetLoading } = useDataset();
  const [filters, setFilters] = useState<OverviewFiltersState>(DEFAULT_OVERVIEW_FILTERS);

  useEffect(() => {
    setFilters(DEFAULT_OVERVIEW_FILTERS);
  }, [activeDatasetId]);

  const sceneFilterPayload = useMemo(
    () => ({
      time_grain: filters.time_grain,
      date_from: filters.date_from || null,
      date_to: filters.date_to || null,
      category: filters.category || null,
      region: filters.region || null,
      channel: filters.channel || null,
    }),
    [filters]
  );

  const dashboardQuery = useQuery({
    queryKey: queryKeys.overview.dashboard(activeDatasetId),
    queryFn: () => overviewApi.getDashboard(activeDatasetId),
    enabled: Boolean(activeDatasetId),
    staleTime: 60_000,
  });

  const scenesQuery = useQuery({
    queryKey: queryKeys.overview.scenes(activeDatasetId, sceneFilterPayload),
    queryFn: () =>
      overviewApi.queryScenes({
        dataset_id: activeDatasetId,
        ...sceneFilterPayload,
      }),
    enabled: Boolean(activeDatasetId),
    staleTime: 30_000,
  });

  const isFiltered = hasActiveOverviewFilters(filters);
  const filterSummary = useMemo(() => buildActiveFilterSummary(filters), [filters]);

  const dashboard = dashboardQuery.data;
  const scenes = scenesQuery.data;
  const baselineCharts = dashboard?.charts;

  const resolvedCharts = useMemo(() => {
    const useSliced = isFiltered && Boolean(scenes);
    const slicedReturn = useSliced ? buildSlicedReturnBarOption(scenes?.by_cat_return) : null;

    return {
      trend: {
        option: useSliced
          ? buildSlicedTrendOption(scenes?.trend, filters.time_grain)
          : baselineCharts?.trend,
        scopeLabel: useSliced ? `受筛选影响 · ${TIME_GRAIN_LABELS[filters.time_grain]}` : '全量基线',
        scopeVariant: (useSliced ? 'default' : 'neutral') as 'default' | 'neutral',
      },
      pie: {
        option: useSliced
          ? buildSlicedCategoryPieOption(scenes?.by_category)
          : baselineCharts?.pie,
        scopeLabel: useSliced ? '受筛选影响' : '全量基线',
        scopeVariant: (useSliced ? 'default' : 'neutral') as 'default' | 'neutral',
      },
      region: {
        option: useSliced
          ? buildSlicedRegionBarOption(scenes?.by_city)
          : baselineCharts?.region,
        scopeLabel: useSliced ? '受筛选影响' : '全量基线',
        scopeVariant: (useSliced ? 'default' : 'neutral') as 'default' | 'neutral',
      },
      rfm: {
        option: baselineCharts?.rfm,
        scopeLabel: isFiltered ? '全量基线统计' : '全量基线',
        scopeVariant: (isFiltered ? 'outline' : 'neutral') as 'outline' | 'neutral',
      },
      returnChart: {
        option: slicedReturn ?? baselineCharts?.return,
        scopeLabel: slicedReturn ? '受筛选影响' : isFiltered ? '全量基线统计' : '全量基线',
        scopeVariant: (slicedReturn ? 'default' : isFiltered ? 'outline' : 'neutral') as
          | 'default'
          | 'outline'
          | 'neutral',
      },
      profit: {
        option: baselineCharts?.profit,
        scopeLabel: isFiltered ? '全量基线统计' : '全量基线',
        scopeVariant: (isFiltered ? 'outline' : 'neutral') as 'outline' | 'neutral',
      },
    };
  }, [isFiltered, scenes, filters.time_grain, baselineCharts]);

  const handleRefresh = () => {
    void dashboardQuery.refetch();
    void scenesQuery.refetch();
  };

  if (datasetLoading || (Boolean(activeDatasetId) && dashboardQuery.isLoading && !dashboard)) {
    return (
      <div>
        <PageHeader
          title="经营总览"
          description="多维 OLAP 经营看板、6 核心 KPI 与一键异常诊断入口"
        />
        <PageSkeleton cards={6} rows={3} />
      </div>
    );
  }

  if (!activeDatasetId) {
    return (
      <div>
        <PageHeader
          title="经营总览"
          description="多维 OLAP 经营看板、6 核心 KPI 与一键异常诊断入口"
        />
        <EmptyState
          icon={<BarChart3 className="h-5 w-5" />}
          title="暂无可用数据集"
          description="请先在数据集管理页面切换可用数据集，或通过三步导入向导上传 CSV 数据。"
          action={
            <Link
              to="/datasets/import"
              className="inline-flex h-9 items-center justify-center rounded-lg bg-[var(--accent)] px-4 text-sm font-medium text-[var(--accent-foreground)] transition-colors hover:bg-[var(--accent-hover)]"
            >
              导入新数据
            </Link>
          }
        />
      </div>
    );
  }

  const isFetchingAny = dashboardQuery.isFetching || scenesQuery.isFetching;

  return (
    <div className="space-y-6">
      <PageHeader
        title="经营总览"
        description={dashboard?.subtitle || '全店销售、客户与商品结构一屏掌握'}
        badge={
          activeDataset ? (
            <Badge variant="default">
              {activeDataset.name} ({activeDataset.schema_pack})
            </Badge>
          ) : null
        }
        actions={
          <>
            <Button
              variant="outline"
              size="sm"
              onClick={handleRefresh}
              disabled={isFetchingAny}
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isFetchingAny ? 'animate-spin' : ''}`} />
              刷新看板
            </Button>
            <Link
              to="/reports"
              className="inline-flex h-8 items-center gap-1.5 rounded-md bg-[var(--accent)] px-3 text-xs font-medium text-[var(--accent-foreground)] shadow-xs transition-colors hover:bg-[var(--accent-hover)]"
            >
              <FileText className="h-3.5 w-3.5" />
              生成分析报告
            </Link>
          </>
        }
      />

      {dashboardQuery.isError && (
        <ErrorBanner
          title="经营看板加载失败"
          message={
            dashboardQuery.error instanceof Error
              ? dashboardQuery.error.message
              : '无法获取经营总览数据，请稍后重试'
          }
          onRetry={() => void dashboardQuery.refetch()}
        />
      )}

      <OnboardingCard />

      <section aria-label="核心经营指标" className="space-y-2">
        <KpiGrid kpis={dashboard?.kpis} filterSummary={filterSummary} />
      </section>

      <section aria-label="多维筛选与切片汇总" className="space-y-3">
        <FilterBar
          datasetId={activeDatasetId}
          value={filters}
          onChange={setFilters}
          onReset={() => setFilters(DEFAULT_OVERVIEW_FILTERS)}
        />

        <Card className="border-[var(--border-subtle)] bg-[var(--bg-surface)]">
          <CardContent className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex flex-wrap items-center gap-2">
              <SlidersHorizontal className="h-4 w-4 text-[var(--accent)]" />
              <Badge variant={isFiltered ? 'default' : 'neutral'}>
                {isFiltered ? '已应用筛选 · 当前切片汇总' : '全量数据切片汇总'}
              </Badge>
              {filterSummary ? (
                <span className="text-xs text-[var(--text-secondary)]">{filterSummary}</span>
              ) : (
                <span className="text-xs text-[var(--text-muted)]">
                  调整上方维度条件即可实时切片下钻并联动「销售额趋势 / 品类 / 地区」图表
                </span>
              )}
            </div>

            {scenesQuery.isLoading ? (
              <div className="flex items-center gap-4">
                <Skeleton className="h-5 w-24" />
                <Skeleton className="h-5 w-20" />
                <Skeleton className="h-5 w-20" />
              </div>
            ) : scenesQuery.isError ? (
              <span className="text-xs text-[var(--danger)]">
                切片查询失败，当前展示全量基线图表
              </span>
            ) : scenes?.summary ? (
              <div className="flex flex-wrap items-center gap-5">
                <div className="text-xs">
                  <span className="text-[var(--text-muted)]">有效 GMV：</span>
                  <span className="tabular-nums font-semibold text-[var(--text-primary)]">
                    {formatCurrency(scenes.summary.total_gmv)}
                  </span>
                </div>
                <div className="text-xs">
                  <span className="text-[var(--text-muted)]">有效订单数：</span>
                  <span className="tabular-nums font-semibold text-[var(--text-primary)]">
                    {formatNumber(scenes.summary.total_orders)}
                  </span>
                </div>
                <div className="text-xs">
                  <span className="text-[var(--text-muted)]">客单价 AOV：</span>
                  <span className="tabular-nums font-semibold text-[var(--text-primary)]">
                    {formatCurrency(scenes.summary.aov)}
                  </span>
                </div>
              </div>
            ) : null}
          </CardContent>
        </Card>
      </section>

      <section aria-label="多维经营图表" className="space-y-4">
        <div className="grid gap-4 lg:grid-cols-12">
          <ChartCard
            className="lg:col-span-7"
            title="销售额趋势"
            description={
              isFiltered
                ? `按${TIME_GRAIN_LABELS[filters.time_grain]}统计销售额与订单数走势`
                : '月度成交额与 3 月移动均线'
            }
            option={resolvedCharts.trend.option}
            defaultEmptyText="当前数据集暂无销售趋势数据"
            scopeLabel={resolvedCharts.trend.scopeLabel}
            scopeVariant={resolvedCharts.trend.scopeVariant}
            filterSummary={filterSummary}
            aiTopic="销售额趋势"
            height={300}
          />
          <ChartCard
            className="lg:col-span-5"
            title="品类销售占比"
            description="各商品品类 GMV 贡献结构"
            option={resolvedCharts.pie.option}
            defaultEmptyText="当前数据集暂无品类占比数据"
            scopeLabel={resolvedCharts.pie.scopeLabel}
            scopeVariant={resolvedCharts.pie.scopeVariant}
            filterSummary={filterSummary}
            aiTopic="品类销售占比"
            height={300}
          />
        </div>

        <div className="grid gap-4 lg:grid-cols-2">
          <ChartCard
            title="地区销售分析"
            description="按城市 / 州别统计成交金额排名"
            option={resolvedCharts.region.option}
            defaultEmptyText="当前数据集暂无地区销售数据"
            scopeLabel={resolvedCharts.region.scopeLabel}
            scopeVariant={resolvedCharts.region.scopeVariant}
            filterSummary={filterSummary}
            aiTopic="地区销售分析"
            height={290}
          />
          <ChartCard
            title="RFM 客户分群"
            description="最近购买间隔（Recency）× 消费金额（Monetary）"
            option={resolvedCharts.rfm.option}
            defaultEmptyText="当前数据集暂无 RFM 客户分群数据"
            scopeLabel={resolvedCharts.rfm.scopeLabel}
            scopeVariant={resolvedCharts.rfm.scopeVariant}
            filterSummary={filterSummary}
            aiTopic="RFM 客户分群"
            height={290}
          />
          <ChartCard
            title="退货率分析"
            description="各品类退货率对比（红色标记 ≥10% 警戒线）"
            option={resolvedCharts.returnChart.option}
            defaultEmptyText="当前数据集不包含退货字段，已自动跳过退货率图表"
            scopeLabel={resolvedCharts.returnChart.scopeLabel}
            scopeVariant={resolvedCharts.returnChart.scopeVariant}
            filterSummary={filterSummary}
            aiTopic="退货率分析"
            height={290}
          />
          <ChartCard
            title="利润分析"
            description="各商品品类毛利表现对比"
            option={resolvedCharts.profit.option}
            defaultEmptyText="当前数据集不包含利润字段，已自动跳过利润图表"
            scopeLabel={resolvedCharts.profit.scopeLabel}
            scopeVariant={resolvedCharts.profit.scopeVariant}
            filterSummary={filterSummary}
            aiTopic="利润分析"
            height={290}
          />
        </div>
      </section>

      {dashboard?.footnote && (
        <p className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-2.5 text-xs leading-relaxed text-[var(--text-muted)]">
          {dashboard.footnote}
        </p>
      )}
    </div>
  );
}

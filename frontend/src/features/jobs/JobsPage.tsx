import * as React from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Activity,
  AlertCircle,
  ArrowRight,
  ChevronDown,
  ChevronUp,
  RefreshCw,
  XCircle,
} from 'lucide-react';
import { toast } from 'sonner';
import { ApiError, jobsApi, queryKeys, type JobItem, type JobStatus } from '@/api';
import { useDataset } from '@/app/DatasetContext';
import { EmptyState, ErrorBanner, PageHeader, PageSkeleton } from '@/components/feedback';
import {
  Badge,
  Button,
  Card,
  CardContent,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui';
import { cn } from '@/lib/cn';
import { formatDateTime } from '@/lib/format';

const JOB_TYPE_LABEL: Record<string, string> = {
  dataset_etl: '数据导入与建模',
  report_generate: '分析报告生成',
};

const JOB_STATUS_META: Record<
  JobStatus | string,
  { label: string; variant: 'default' | 'success' | 'danger' | 'warning' | 'neutral' }
> = {
  pending: { label: '排队中', variant: 'warning' },
  running: { label: '运行中', variant: 'default' },
  succeeded: { label: '已完成', variant: 'success' },
  failed: { label: '失败', variant: 'danger' },
  cancelled: { label: '已取消', variant: 'neutral' },
};

type StatusFilter = 'all' | 'active' | 'succeeded' | 'failed';

function extractDatasetFromResult(result: JobItem['result']): { id: string | null; name: string | null } {
  if (!result || typeof result !== 'object') {
    return { id: null, name: null };
  }
  const obj = result as {
    dataset?: { id?: unknown; name?: unknown } | null;
    dataset_id?: unknown;
  };
  const nestedId = obj.dataset && typeof obj.dataset.id === 'string' && obj.dataset.id.trim()
    ? obj.dataset.id
    : null;
  const fallbackId = typeof obj.dataset_id === 'string' && obj.dataset_id.trim()
    ? obj.dataset_id
    : null;
  const name = obj.dataset && typeof obj.dataset.name === 'string' && obj.dataset.name.trim()
    ? obj.dataset.name
    : null;
  return { id: nestedId ?? fallbackId, name };
}

export function JobsPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { setActiveDatasetId } = useDataset();

  const [statusFilter, setStatusFilter] = React.useState<StatusFilter>('all');
  const [expandedErrors, setExpandedErrors] = React.useState<Record<string, boolean>>({});
  const [cancellingId, setCancellingId] = React.useState<string | null>(null);

  const {
    data: jobs = [],
    isLoading,
    isFetching,
    error,
    refetch,
  } = useQuery({
    queryKey: queryKeys.jobs.all,
    queryFn: async () => (await jobsApi.list()).jobs,
    refetchInterval: (query) => {
      const list = query.state.data ?? [];
      const hasActive = list.some((j) => j.status === 'pending' || j.status === 'running');
      return hasActive ? 2000 : false;
    },
  });

  const activeCount = React.useMemo(
    () => jobs.filter((j) => j.status === 'pending' || j.status === 'running').length,
    [jobs]
  );

  const counts = React.useMemo(() => {
    let active = 0;
    let succeeded = 0;
    let failed = 0;
    for (const job of jobs) {
      if (job.status === 'pending' || job.status === 'running') active += 1;
      else if (job.status === 'succeeded') succeeded += 1;
      else if (job.status === 'failed' || job.status === 'cancelled') failed += 1;
    }
    return { all: jobs.length, active, succeeded, failed };
  }, [jobs]);

  const filteredJobs = React.useMemo(() => {
    if (statusFilter === 'all') return jobs;
    if (statusFilter === 'active') {
      return jobs.filter((j) => j.status === 'pending' || j.status === 'running');
    }
    if (statusFilter === 'succeeded') {
      return jobs.filter((j) => j.status === 'succeeded');
    }
    return jobs.filter((j) => j.status === 'failed' || j.status === 'cancelled');
  }, [jobs, statusFilter]);

  const toggleError = React.useCallback((jobId: string) => {
    setExpandedErrors((prev) => ({ ...prev, [jobId]: !prev[jobId] }));
  }, []);

  const handleCancel = React.useCallback(
    async (jobId: string) => {
      setCancellingId(jobId);
      try {
        await jobsApi.cancel(jobId);
        toast.info('已取消任务');
        await queryClient.invalidateQueries({ queryKey: queryKeys.jobs.all });
      } catch (err) {
        const message = err instanceof ApiError ? err.detail : '取消任务失败，请稍后重试';
        toast.error(message);
      } finally {
        setCancellingId((current) => (current === jobId ? null : current));
      }
    },
    [queryClient]
  );

  const handleGoResult = React.useCallback(
    (job: JobItem) => {
      if (job.job_type === 'dataset_etl') {
        const { id: datasetId, name: datasetName } = extractDatasetFromResult(job.result);
        if (datasetId) {
          setActiveDatasetId(datasetId);
          toast.success(datasetName ? `已切换当前数据集为「${datasetName}」` : '已切换当前数据集');
        }
        navigate('/overview');
        return;
      }
      if (job.job_type === 'report_generate') {
        navigate('/reports');
      }
    },
    [setActiveDatasetId, navigate]
  );

  if (isLoading) {
    return <PageSkeleton cards={0} rows={6} />;
  }

  const errorMessage = error instanceof ApiError ? error.detail : error instanceof Error ? error.message : '';

  return (
    <div className="space-y-6">
      <PageHeader
        title="异步任务中心"
        description="监控数据导入 ETL 与分析报告生成的实时进度、失败原因与结果直达"
        badge={
          <Badge variant={activeCount > 0 ? 'default' : 'neutral'} className="tabular-nums">
            运行中 {activeCount}
          </Badge>
        }
        actions={
          <Button
            variant="outline"
            size="sm"
            onClick={() => void refetch()}
            disabled={isFetching}
          >
            <RefreshCw className={cn('h-3.5 w-3.5', isFetching && 'animate-spin')} />
            手动刷新
          </Button>
        }
      />

      {errorMessage && (
        <ErrorBanner
          title="加载任务列表失败"
          message={errorMessage}
          onRetry={() => void refetch()}
        />
      )}

      {jobs.length === 0 ? (
        <EmptyState
          icon={<Activity className="h-5 w-5" />}
          title="暂无异步任务记录"
          description="当您在“数据导入”上传 CSV 或在“报告中心”异步生成分析报告时，任务进度会在此实时展示。"
          action={
            <div className="flex flex-wrap items-center justify-center gap-2">
              <Button variant="outline" size="sm" onClick={() => navigate('/datasets/import')}>
                前往导入数据
              </Button>
              <Button size="sm" onClick={() => navigate('/reports')}>
                前往报告中心
              </Button>
            </div>
          }
        />
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            {(
              [
                { key: 'all', label: '全部任务', count: counts.all },
                { key: 'active', label: '进行中', count: counts.active },
                { key: 'succeeded', label: '已完成', count: counts.succeeded },
                { key: 'failed', label: '失败 / 已取消', count: counts.failed },
              ] as const
            ).map((tab) => (
              <Button
                key={tab.key}
                variant={statusFilter === tab.key ? 'default' : 'outline'}
                size="sm"
                onClick={() => setStatusFilter(tab.key)}
                className="tabular-nums"
              >
                {tab.label} ({tab.count})
              </Button>
            ))}
          </div>

          {filteredJobs.length === 0 ? (
            <EmptyState
              icon={<Activity className="h-5 w-5" />}
              title="当前筛选条件下无任务"
              description="可切换上方筛选标签查看全部历史任务。"
              action={
                <Button variant="outline" size="sm" onClick={() => setStatusFilter('all')}>
                  查看全部任务
                </Button>
              }
            />
          ) : (
            <Card>
              <CardContent className="p-0">
                <Table>
                  <TableHeader>
                    <TableRow className="hover:bg-transparent">
                      <TableHead className="w-[110px]">任务 ID</TableHead>
                      <TableHead className="min-w-[160px]">任务类型</TableHead>
                      <TableHead className="w-[100px]">状态</TableHead>
                      <TableHead className="min-w-[180px]">执行进度</TableHead>
                      <TableHead className="min-w-[150px]">创建时间</TableHead>
                      <TableHead className="min-w-[150px]">更新时间</TableHead>
                      <TableHead className="text-right min-w-[190px]">操作</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {filteredJobs.map((job) => {
                      const statusMeta = JOB_STATUS_META[job.status] ?? {
                        label: job.status,
                        variant: 'neutral' as const,
                      };
                      const isActive = job.status === 'pending' || job.status === 'running';
                      const pct = Math.min(
                        100,
                        Math.max(
                          0,
                          Math.round((job.status === 'succeeded' ? 1 : job.progress || 0) * 100)
                        )
                      );
                      const barColor =
                        job.status === 'failed'
                          ? 'bg-[var(--danger)]'
                          : job.status === 'succeeded'
                            ? 'bg-[var(--success)]'
                            : 'bg-[var(--accent)]';
                      const { name: datasetName } =
                        job.job_type === 'dataset_etl'
                          ? extractDatasetFromResult(job.result)
                          : { name: null };
                      const hasError = Boolean(job.error_msg && job.error_msg.trim());
                      const isExpanded = Boolean(expandedErrors[job.id]);

                      return (
                        <React.Fragment key={job.id}>
                          <TableRow>
                            <TableCell className="font-mono text-xs text-[var(--text-muted)] tabular-nums">
                              #{job.id.slice(0, 8)}
                            </TableCell>
                            <TableCell>
                              <div className="font-medium text-[var(--text-primary)]">
                                {JOB_TYPE_LABEL[job.job_type] || job.job_type}
                              </div>
                              {datasetName && (
                                <div className="mt-0.5 text-xs text-[var(--text-muted)]">
                                  数据集：{datasetName}
                                </div>
                              )}
                            </TableCell>
                            <TableCell>
                              <Badge variant={statusMeta.variant}>{statusMeta.label}</Badge>
                            </TableCell>
                            <TableCell>
                              <div className="flex items-center gap-2.5">
                                <div className="h-2 flex-1 overflow-hidden rounded-full bg-[var(--bg-elevated)]">
                                  <div
                                    className={cn('h-full rounded-full transition-all', barColor)}
                                    style={{ width: `${pct}%` }}
                                  />
                                </div>
                                <span className="w-10 text-right text-xs font-medium text-[var(--text-secondary)] tabular-nums">
                                  {pct}%
                                </span>
                              </div>
                            </TableCell>
                            <TableCell className="text-xs text-[var(--text-muted)] tabular-nums">
                              {formatDateTime(job.created_at)}
                            </TableCell>
                            <TableCell className="text-xs text-[var(--text-muted)] tabular-nums">
                              {formatDateTime(job.updated_at)}
                            </TableCell>
                            <TableCell className="text-right">
                              <div className="flex items-center justify-end gap-1.5">
                                {hasError && (
                                  <Button
                                    variant="ghost"
                                    size="sm"
                                    onClick={() => toggleError(job.id)}
                                    className="h-7 px-2 text-xs text-[var(--danger)]"
                                  >
                                    <AlertCircle className="h-3.5 w-3.5" />
                                    错误详情
                                    {isExpanded ? (
                                      <ChevronUp className="h-3.5 w-3.5" />
                                    ) : (
                                      <ChevronDown className="h-3.5 w-3.5" />
                                    )}
                                  </Button>
                                )}

                                {isActive && (
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    disabled={cancellingId === job.id}
                                    onClick={() => void handleCancel(job.id)}
                                    className="h-7 px-2.5 text-xs"
                                  >
                                    <XCircle className="h-3.5 w-3.5" />
                                    {cancellingId === job.id ? '取消中…' : '取消'}
                                  </Button>
                                )}

                                {job.status === 'succeeded' && job.job_type === 'dataset_etl' && (
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    onClick={() => handleGoResult(job)}
                                    className="h-7 px-2.5 text-xs"
                                  >
                                    查看总览
                                    <ArrowRight className="h-3.5 w-3.5" />
                                  </Button>
                                )}

                                {job.status === 'succeeded' && job.job_type === 'report_generate' && (
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    onClick={() => handleGoResult(job)}
                                    className="h-7 px-2.5 text-xs"
                                  >
                                    查看报告
                                    <ArrowRight className="h-3.5 w-3.5" />
                                  </Button>
                                )}
                              </div>
                            </TableCell>
                          </TableRow>

                          {hasError && isExpanded && (
                            <TableRow className="bg-[var(--bg-canvas)]/60 hover:bg-[var(--bg-canvas)]/60">
                              <TableCell colSpan={7} className="px-4 py-3">
                                <div className="rounded-lg border border-[var(--danger)]/30 bg-[var(--danger-soft)] p-3 text-xs text-[var(--danger)]">
                                  <div className="mb-1 font-semibold">任务异常详情</div>
                                  <p className="whitespace-pre-wrap break-words leading-relaxed opacity-95">
                                    {job.error_msg}
                                  </p>
                                </div>
                              </TableCell>
                            </TableRow>
                          )}
                        </React.Fragment>
                      );
                    })}
                  </TableBody>
                </Table>
              </CardContent>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}

import * as React from 'react';
import { useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { Activity, ArrowRight, ExternalLink, RefreshCw, XCircle } from 'lucide-react';
import { toast } from 'sonner';
import { ApiError, jobsApi, queryKeys, type JobItem, type JobStatus } from '@/api';
import { useDataset } from '@/app/DatasetContext';
import {
  Badge,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui';
import { formatDateTime } from '@/lib/format';

export interface JobTrayDrawerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  jobs: JobItem[];
  onRefresh: () => void;
}

const JOB_TYPE_LABEL: Record<string, string> = {
  dataset_etl: '数据导入与建模',
  report_generate: '分析报告生成',
};

const JOB_STATUS_BADGE: Record<
  string,
  { label: string; variant: 'default' | 'success' | 'danger' | 'warning' | 'neutral' }
> = {
  pending: { label: '排队中', variant: 'warning' },
  running: { label: '运行中', variant: 'default' },
  succeeded: { label: '已完成', variant: 'success' },
  failed: { label: '失败', variant: 'danger' },
  cancelled: { label: '已取消', variant: 'neutral' },
};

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

function summarizeError(errorMsg: string, maxLen = 96): string {
  const normalized = errorMsg.replace(/\s+/g, ' ').trim();
  if (!normalized) return '任务执行失败，请前往任务中心查看详情。';
  return normalized.length > maxLen ? `${normalized.slice(0, maxLen)}…` : normalized;
}

export function JobTrayDrawer({ open, onOpenChange, jobs, onRefresh }: JobTrayDrawerProps) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { setActiveDatasetId } = useDataset();

  const prevStatusMapRef = React.useRef<Map<string, JobStatus>>(new Map());
  const initializedRef = React.useRef(false);
  const [cancellingId, setCancellingId] = React.useState<string | null>(null);

  React.useEffect(() => {
    const queryState = queryClient.getQueryState(queryKeys.jobs.all);
    const isInitialSnapshotReady =
      jobs.length > 0 ||
      (queryState?.status === 'success' && (queryState?.dataUpdatedAt ?? 0) > 0);

    if (!initializedRef.current) {
      if (!isInitialSnapshotReady) return;
      const baseline = new Map<string, JobStatus>();
      for (const job of jobs) {
        baseline.set(job.id, job.status);
      }
      prevStatusMapRef.current = baseline;
      initializedRef.current = true;
      return;
    }

    const prevMap = prevStatusMapRef.current;
    const nextMap = new Map<string, JobStatus>();
    let hasTerminalUpdate = false;

    for (const job of jobs) {
      nextMap.set(job.id, job.status);
      const prevStatus = prevMap.get(job.id);
      const newlyObservedTerminal =
        prevStatus === undefined && (job.status === 'succeeded' || job.status === 'failed');
      const transitionedFromActive =
        (prevStatus === 'pending' || prevStatus === 'running') &&
        (job.status === 'succeeded' || job.status === 'failed');

      if (!newlyObservedTerminal && !transitionedFromActive) {
        continue;
      }

      hasTerminalUpdate = true;

      if (job.status === 'succeeded') {
        if (job.job_type === 'dataset_etl') {
          const { id: datasetId, name: datasetName } = extractDatasetFromResult(job.result);
          toast.success(
            datasetName ? `数据集「${datasetName}」导入与建模完成` : '数据导入与建模完成',
            {
              id: `job-${job.id}-succeeded`,
              description: '数据清洗、RFM 分群与宽表建模已就绪。',
              action: {
                label: '设为当前并看总览',
                onClick: () => {
                  if (datasetId) {
                    setActiveDatasetId(datasetId);
                  }
                  onOpenChange(false);
                  navigate('/overview');
                },
              },
            }
          );
        } else if (job.job_type === 'report_generate') {
          toast.success('分析报告生成完成', {
            id: `job-${job.id}-succeeded`,
            description: '可立即在报告中心安全预览或导出 PDF / Markdown / HTML。',
            action: {
              label: '立即预览报告',
              onClick: () => {
                onOpenChange(false);
                navigate('/reports');
              },
            },
          });
        } else {
          toast.success(`任务 #${job.id.slice(0, 8)} 已完成`, {
            id: `job-${job.id}-succeeded`,
          });
        }
      } else if (job.status === 'failed') {
        const typeLabel = JOB_TYPE_LABEL[job.job_type] || job.job_type;
        toast.error(`${typeLabel}失败`, {
          id: `job-${job.id}-failed`,
          description: summarizeError(job.error_msg),
        });
      }
    }

    prevStatusMapRef.current = nextMap;

    if (hasTerminalUpdate) {
      void queryClient.invalidateQueries({ queryKey: queryKeys.datasets.all });
      void queryClient.invalidateQueries({ queryKey: queryKeys.reports.all });
    }
  }, [jobs, queryClient, navigate, setActiveDatasetId, onOpenChange]);

  const handleCancel = React.useCallback(
    async (jobId: string) => {
      setCancellingId(jobId);
      try {
        await jobsApi.cancel(jobId);
        toast.info('已提交取消任务请求');
        await queryClient.invalidateQueries({ queryKey: queryKeys.jobs.all });
        onRefresh();
      } catch (err) {
        const message = err instanceof ApiError ? err.detail : '取消任务失败，请稍后重试';
        toast.error(message);
      } finally {
        setCancellingId((current) => (current === jobId ? null : current));
      }
    },
    [queryClient, onRefresh]
  );

  const handleOpenResult = React.useCallback(
    (job: JobItem) => {
      if (job.job_type === 'dataset_etl') {
        const { id: datasetId } = extractDatasetFromResult(job.result);
        if (datasetId) {
          setActiveDatasetId(datasetId);
        }
        onOpenChange(false);
        navigate('/overview');
        return;
      }
      if (job.job_type === 'report_generate') {
        onOpenChange(false);
        navigate('/reports');
      }
    },
    [setActiveDatasetId, onOpenChange, navigate]
  );

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent side="right" className="gap-4">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Activity className="h-4 w-4 text-[var(--accent)]" />
            异步任务托盘
          </DialogTitle>
          <DialogDescription>
            跟踪数据导入与建模、分析报告生成进度，运行中任务每 2 秒自动刷新。
          </DialogDescription>
        </DialogHeader>

        <div className="flex items-center justify-between">
          <Button variant="outline" size="sm" onClick={onRefresh}>
            <RefreshCw className="h-3.5 w-3.5" />
            刷新
          </Button>
          <Button
            variant="link"
            size="sm"
            onClick={() => {
              onOpenChange(false);
              navigate('/jobs');
            }}
          >
            打开完整任务中心
            <ExternalLink className="h-3.5 w-3.5" />
          </Button>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto pr-1">
          {jobs.length === 0 ? (
            <div className="rounded-lg border border-dashed border-[var(--border-subtle)] p-6 text-center text-xs text-[var(--text-muted)]">
              暂无异步任务记录
            </div>
          ) : (
            jobs.slice(0, 15).map((job) => {
              const statusMeta = JOB_STATUS_BADGE[job.status] ?? {
                label: job.status,
                variant: 'neutral' as const,
              };
              const isActive = job.status === 'pending' || job.status === 'running';
              const pct = Math.min(
                100,
                Math.max(0, Math.round((job.status === 'succeeded' ? 1 : job.progress || 0) * 100))
              );
              const barColor =
                job.status === 'failed'
                  ? 'bg-[var(--danger)]'
                  : job.status === 'succeeded'
                    ? 'bg-[var(--success)]'
                    : 'bg-[var(--accent)]';

              return (
                <div
                  key={job.id}
                  className="space-y-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-medium text-[var(--text-primary)]">
                      {JOB_TYPE_LABEL[job.job_type] || job.job_type}
                    </span>
                    <Badge variant={statusMeta.variant}>{statusMeta.label}</Badge>
                  </div>

                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--bg-elevated)]">
                    <div
                      className={`h-full rounded-full transition-all ${barColor}`}
                      style={{ width: `${pct}%` }}
                    />
                  </div>

                  <div className="flex items-center justify-between text-[11px] text-[var(--text-muted)] tabular-nums">
                    <span>#{job.id.slice(0, 8)}</span>
                    <span>
                      {pct}% · {formatDateTime(job.created_at)}
                    </span>
                  </div>

                  {job.error_msg && (
                    <div className="rounded bg-[var(--danger-soft)] px-2 py-1.5 text-[11px] text-[var(--danger)]">
                      {summarizeError(job.error_msg, 140)}
                    </div>
                  )}

                  {(isActive ||
                    (job.status === 'succeeded' &&
                      (job.job_type === 'dataset_etl' || job.job_type === 'report_generate'))) && (
                    <div className="flex items-center justify-end gap-2 pt-0.5">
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
                          variant="ghost"
                          size="sm"
                          onClick={() => handleOpenResult(job)}
                          className="h-7 px-2.5 text-xs text-[var(--accent)]"
                        >
                          设为当前并看总览
                          <ArrowRight className="h-3.5 w-3.5" />
                        </Button>
                      )}
                      {job.status === 'succeeded' && job.job_type === 'report_generate' && (
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => handleOpenResult(job)}
                          className="h-7 px-2.5 text-xs text-[var(--accent)]"
                        >
                          立即预览报告
                          <ArrowRight className="h-3.5 w-3.5" />
                        </Button>
                      )}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

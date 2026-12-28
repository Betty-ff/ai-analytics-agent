import { useNavigate } from 'react-router-dom';
import { Activity, ExternalLink, RefreshCw } from 'lucide-react';
import type { JobItem } from '@/api';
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

export function JobTrayDrawer({ open, onOpenChange, jobs, onRefresh }: JobTrayDrawerProps) {
  const navigate = useNavigate();

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent side="right" className="gap-4">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Activity className="h-4 w-4 text-[var(--accent)]" />
            异步任务托盘
          </DialogTitle>
          <DialogDescription>
            跟踪数据导入 ETL 与报告生成任务进度，运行中任务每 2 秒自动刷新。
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
              const pct = Math.min(100, Math.max(0, Math.round((job.progress || 0) * 100)));
              return (
                <div
                  key={job.id}
                  className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3 space-y-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-medium text-[var(--text-primary)]">
                      {JOB_TYPE_LABEL[job.job_type] || job.job_type}
                    </span>
                    <Badge variant={statusMeta.variant}>{statusMeta.label}</Badge>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--bg-elevated)]">
                    <div
                      className="h-full rounded-full bg-[var(--accent)] transition-all"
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
                    <div className="rounded bg-[var(--danger-soft)] px-2 py-1 text-[11px] text-[var(--danger)]">
                      {job.error_msg}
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

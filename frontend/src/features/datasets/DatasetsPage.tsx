import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import {
  BarChart3,
  Check,
  Database,
  MessageSquare,
  RotateCcw,
  Upload,
} from 'lucide-react';
import { toast } from 'sonner';
import { ApiError, datasetsApi, queryKeys, type DatasetItem } from '@/api';
import { useDataset } from '@/app/DatasetContext';
import { EmptyState, PageHeader, PageSkeleton } from '@/components/feedback';
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardFooter,
  CardHeader,
  CardTitle,
} from '@/components/ui';
import { formatDateTime, formatNumber } from '@/lib/format';

function getSchemaPackMeta(pack: string): {
  label: string;
  variant: 'info' | 'purple' | 'cyan' | 'neutral';
} {
  switch (pack) {
    case 'builtin':
      return { label: 'builtin · 内置演示', variant: 'info' };
    case 'olist':
      return { label: 'olist · 9表基准', variant: 'purple' };
    case 'custom':
      return { label: 'custom · 自有导入', variant: 'cyan' };
    default:
      return { label: pack || 'custom', variant: 'neutral' };
  }
}

function getStatusMeta(status: string): {
  label: string;
  variant: 'success' | 'warning' | 'danger' | 'neutral';
} {
  switch (status) {
    case 'ready':
      return { label: '就绪', variant: 'success' };
    case 'processing':
      return { label: '处理中', variant: 'warning' };
    case 'failed':
      return { label: '失败', variant: 'danger' };
    default:
      return { label: status || '未知', variant: 'neutral' };
  }
}

export function DatasetsPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { datasets, activeDatasetId, setActiveDatasetId, isLoading, refetchDatasets } =
    useDataset();

  const restoreMutation = useMutation({
    mutationFn: () => datasetsApi.restoreBuiltin(),
    onSuccess: async (res) => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.datasets.all });
      await refetchDatasets();
      if (res.dataset?.id) {
        setActiveDatasetId(res.dataset.id);
      }
      toast.success('内置演示数据集已恢复并设为当前数据集');
    },
    onError: (err) => {
      const msg = err instanceof ApiError ? err.detail : '恢复内置数据集失败，请稍后重试';
      toast.error(msg);
    },
  });

  const handleSetActive = (ds: DatasetItem) => {
    setActiveDatasetId(ds.id);
    toast.success(`已切换当前数据集为「${ds.name}」`);
  };

  const handleGoOverview = (ds: DatasetItem) => {
    setActiveDatasetId(ds.id);
    navigate('/overview');
  };

  const handleGoChat = (ds: DatasetItem) => {
    setActiveDatasetId(ds.id);
    navigate('/chat');
  };

  if (isLoading && datasets.length === 0) {
    return <PageSkeleton cards={3} rows={2} />;
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="数据集管理"
        description="管理工作空间内的内置演示数据、Olist 基准与上传宽表数据集"
        badge={
          <Badge variant="neutral" className="tabular-nums">
            共 {datasets.length} 个数据集
          </Badge>
        }
        actions={
          <>
            <Button
              variant="outline"
              onClick={() => restoreMutation.mutate()}
              disabled={restoreMutation.isPending}
            >
              <RotateCcw className="h-4 w-4" />
              {restoreMutation.isPending ? '恢复中...' : '恢复内置数据'}
            </Button>
            <Button onClick={() => navigate('/datasets/import')}>
              <Upload className="h-4 w-4" />
              导入新数据
            </Button>
          </>
        }
      />

      {datasets.length === 0 ? (
        <EmptyState
          icon={<Database className="h-5 w-5" />}
          title="工作空间暂无数据集"
          description="您可以一键恢复内置电商演示数据集，或通过三步向导上传自有 CSV 订单数据。"
          action={
            <div className="flex flex-wrap items-center justify-center gap-2">
              <Button
                variant="outline"
                onClick={() => restoreMutation.mutate()}
                disabled={restoreMutation.isPending}
              >
                <RotateCcw className="h-4 w-4" />
                恢复内置数据
              </Button>
              <Button onClick={() => navigate('/datasets/import')}>
                <Upload className="h-4 w-4" />
                导入新数据
              </Button>
            </div>
          }
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {datasets.map((ds) => {
            const isActive = ds.id === activeDatasetId;
            const isReady = ds.status === 'ready';
            const packMeta = getSchemaPackMeta(ds.schema_pack);
            const statusMeta = getStatusMeta(ds.status);
            const shortHash = ds.version_hash ? ds.version_hash.slice(0, 8) : '—';

            return (
              <Card
                key={ds.id}
                className={`flex flex-col justify-between transition-colors ${
                  isActive
                    ? 'border-[var(--accent)] ring-1 ring-[var(--accent)]/30'
                    : 'hover:border-[var(--border-strong)]'
                }`}
              >
                <CardHeader className="pb-3">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 space-y-1.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <CardTitle className="truncate text-base" title={ds.name}>
                          {ds.name}
                        </CardTitle>
                        {isActive && (
                          <Badge variant="default" className="shrink-0">
                            <Check className="h-3 w-3" />
                            当前激活
                          </Badge>
                        )}
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge variant={packMeta.variant}>{packMeta.label}</Badge>
                        <Badge variant={statusMeta.variant}>{statusMeta.label}</Badge>
                      </div>
                    </div>
                  </div>
                </CardHeader>

                <CardContent className="pb-4">
                  <dl className="grid grid-cols-2 gap-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/70 p-3 text-xs">
                    <div>
                      <dt className="text-[var(--text-muted)]">数据行数</dt>
                      <dd className="mt-1 text-sm font-semibold text-[var(--text-primary)] tabular-nums">
                        {formatNumber(ds.row_count)} 行
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[var(--text-muted)]">版本哈希</dt>
                      <dd className="mt-1 font-mono text-sm font-medium text-[var(--text-secondary)] tabular-nums">
                        {shortHash}
                      </dd>
                    </div>
                    {ds.created_at && (
                      <div className="col-span-2 border-t border-[var(--border-subtle)] pt-2 flex items-center justify-between gap-2">
                        <dt className="text-[var(--text-muted)]">创建时间</dt>
                        <dd className="text-[var(--text-secondary)] tabular-nums">
                          {formatDateTime(ds.created_at)}
                        </dd>
                      </div>
                    )}
                  </dl>
                </CardContent>

                <CardFooter className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-3">
                  <Button
                    type="button"
                    variant={isActive ? 'secondary' : 'outline'}
                    size="sm"
                    disabled={isActive || !isReady}
                    onClick={() => handleSetActive(ds)}
                  >
                    <Check className="h-3.5 w-3.5" />
                    {isActive ? '已设为当前' : '设为当前'}
                  </Button>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      disabled={!isReady}
                      onClick={() => handleGoOverview(ds)}
                    >
                      <BarChart3 className="h-3.5 w-3.5" />
                      查看总览
                    </Button>
                    <Button
                      type="button"
                      variant="default"
                      size="sm"
                      disabled={!isReady}
                      onClick={() => handleGoChat(ds)}
                    >
                      <MessageSquare className="h-3.5 w-3.5" />
                      去问数
                    </Button>
                  </div>
                </CardFooter>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}

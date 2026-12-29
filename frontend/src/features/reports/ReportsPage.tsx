import * as React from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  Download,
  Eye,
  FileCode2,
  FileText,
  Loader2,
  RefreshCw,
  Rocket,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { toast } from 'sonner';
import {
  ApiError,
  queryKeys,
  reportsApi,
  type JobItem,
  type ReportSectionDef,
} from '@/api';
import { useDataset } from '@/app/DatasetContext';
import {
  EmptyState,
  ErrorBanner,
  PageHeader,
  PageSkeleton,
} from '@/components/feedback';
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Switch,
} from '@/components/ui';
import { formatDateTime } from '@/lib/format';
import { ReportPreviewDrawer, type ReportDisplayItem } from './ReportPreviewDrawer';
import { SectionSelector, getSectionTitle } from './SectionSelector';

function isLlmRelatedError(message: string): boolean {
  const lower = message.toLowerCase();
  return (
    lower.includes('llm') ||
    lower.includes('openai') ||
    lower.includes('api_key') ||
    lower.includes('model') ||
    lower.includes('timeout') ||
    lower.includes('连接') ||
    lower.includes('大模型')
  );
}

export function ReportsPage() {
  const queryClient = useQueryClient();
  const { datasets, activeDatasetId, activeDataset, isLoading: datasetLoading } = useDataset();

  const [selectedSections, setSelectedSections] = React.useState<string[]>([]);
  const [sectionDefs, setSectionDefs] = React.useState<ReportSectionDef[]>([]);
  const [useLlm, setUseLlm] = React.useState(true);
  const [forceRefresh, setForceRefresh] = React.useState(false);
  const [generateError, setGenerateError] = React.useState<string | null>(null);

  const [previewTarget, setPreviewTarget] = React.useState<ReportDisplayItem | null>(null);
  const [deleteTarget, setDeleteTarget] = React.useState<ReportDisplayItem | null>(null);
  const [downloadingKey, setDownloadingKey] = React.useState<string | null>(null);

  const datasetNameMap = React.useMemo(() => {
    const map = new Map<string, string>();
    for (const ds of datasets) {
      map.set(ds.id, ds.name);
    }
    return map;
  }, [datasets]);

  const sectionLabelMap = React.useMemo(() => {
    const map = new Map<string, string>();
    for (const sec of sectionDefs) {
      map.set(sec.key, getSectionTitle(sec));
    }
    return map;
  }, [sectionDefs]);

  const reportsQuery = useQuery({
    queryKey: queryKeys.reports.all,
    queryFn: async () => (await reportsApi.list()).reports as ReportDisplayItem[],
    staleTime: 30_000,
  });

  const generateMutation = useMutation({
    mutationFn: (overrideUseLlm?: boolean) => {
      const effectiveUseLlm = overrideUseLlm !== undefined ? overrideUseLlm : useLlm;
      return reportsApi.generate({
        dataset_id: activeDatasetId || undefined,
        sections: selectedSections,
        use_llm: effectiveUseLlm,
        force_refresh: forceRefresh,
        async_mode: true,
      });
    },
    onSuccess: async (res, overrideUseLlm) => {
      const effectiveUseLlm = overrideUseLlm !== undefined ? overrideUseLlm : useLlm;
      setGenerateError(null);
      if (res.job) {
        const createdJob = res.job;
        queryClient.setQueryData<JobItem[]>(queryKeys.jobs.all, (prev = []) => [
          createdJob,
          ...prev.filter((item) => item.id !== createdJob.id),
        ]);
      }
      await queryClient.invalidateQueries({ queryKey: queryKeys.jobs.all });
      if (!res.job && res.report_id) {
        await queryClient.invalidateQueries({ queryKey: queryKeys.reports.all });
      }
      toast.success(
        effectiveUseLlm
          ? '异步报告生成任务已提交（含 AI 叙事点评），请在任务托盘关注进度'
          : '异步报告生成任务已提交（纯统计模式），请在任务托盘关注进度'
      );
    },
    onError: (err, overrideUseLlm) => {
      const effectiveUseLlm = overrideUseLlm !== undefined ? overrideUseLlm : useLlm;
      const detail =
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : '提交报告生成任务失败，请稍后重试';
      setGenerateError(detail);
      if (effectiveUseLlm) {
        toast.error(`${detail}（若外部 LLM 不可用，可关闭「启用 AI 叙事点评」后重试）`);
      } else {
        toast.error(detail);
      }
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (reportId: string) => reportsApi.delete(reportId),
    onSuccess: async (_, deletedId) => {
      if (previewTarget?.id === deletedId) {
        setPreviewTarget(null);
      }
      setDeleteTarget(null);
      await queryClient.invalidateQueries({ queryKey: queryKeys.reports.all });
      toast.success('报告已删除');
    },
    onError: (err) => {
      const detail =
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : '删除报告失败，请稍后重试';
      toast.error(detail);
    },
  });

  const handleDownload = async (report: ReportDisplayItem, format: 'pdf' | 'md' | 'html') => {
    const key = `${report.id}:${format}`;
    setDownloadingKey(key);
    try {
      await reportsApi.download(report.id, format);
      toast.success(`已开始下载 ${format.toUpperCase()} 格式报告`);
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : `下载 ${format.toUpperCase()} 报告失败`;
      toast.error(msg);
    } finally {
      setDownloadingKey(null);
    }
  };

  const handleRetryWithoutLlm = () => {
    setUseLlm(false);
    setGenerateError(null);
    generateMutation.mutate(false);
  };

  const reports = reportsQuery.data ?? [];

  if (datasetLoading && reportsQuery.isLoading) {
    return (
      <div>
        <PageHeader
          title="报告中心"
          description="自定义章节组合、可选 AI 叙事点评、安全沙箱预览与多格式导出"
        />
        <PageSkeleton cards={3} rows={3} />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="报告中心"
        description="自定义章节组合、可选 AI 叙事点评、安全沙箱预览与多格式导出"
        badge={
          activeDataset ? (
            <Badge variant="default">
              {activeDataset.name} ({activeDataset.schema_pack})
            </Badge>
          ) : null
        }
        actions={
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => void reportsQuery.refetch()}
            disabled={reportsQuery.isFetching}
          >
            <RefreshCw className={`h-3.5 w-3.5 ${reportsQuery.isFetching ? 'animate-spin' : ''}`} />
            刷新列表
          </Button>
        }
      />

      {/* Generation Config Card */}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-[var(--accent)]" />
                生成分析报告
              </CardTitle>
              <CardDescription className="mt-1">
                基于当前激活数据集异步生成多格式分析报告（支持缓存复用与后台任务队列追踪）。
              </CardDescription>
            </div>
            {activeDataset && (
              <Badge variant="info">
                目标数据集：{activeDataset.name}
              </Badge>
            )}
          </div>
        </CardHeader>

        <CardContent className="space-y-5">
          {!activeDatasetId && (
            <div className="flex items-start gap-2.5 rounded-lg border border-[var(--warning)]/35 bg-[var(--warning-soft)] px-3.5 py-2.5 text-xs text-[var(--warning)]">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>当前未选中数据集，请先在顶部或数据集管理页面选择一个可用数据集。</span>
            </div>
          )}

          <SectionSelector
            value={selectedSections}
            onChange={setSelectedSections}
            disabled={generateMutation.isPending}
            onSectionsLoaded={setSectionDefs}
          />

          <div className="grid gap-3 md:grid-cols-2">
            <div className="flex items-center justify-between gap-4 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/70 p-3.5">
              <div className="space-y-0.5">
                <div className="text-sm font-medium text-[var(--text-primary)]">
                  启用 AI 叙事点评
                </div>
                <p className="text-xs text-[var(--text-muted)]">
                  调用大模型补充洞察解读；若外部大模型不可用，关闭此开关仍可生成完整统计图表报告。
                </p>
              </div>
              <Switch
                checked={useLlm}
                onCheckedChange={setUseLlm}
                disabled={generateMutation.isPending}
                aria-label="启用 AI 叙事点评"
              />
            </div>

            <div className="flex items-center justify-between gap-4 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/70 p-3.5">
              <div className="space-y-0.5">
                <div className="text-sm font-medium text-[var(--text-primary)]">
                  忽略缓存强制重新生成
                </div>
                <p className="text-xs text-[var(--text-muted)]">
                  默认优先命中同版本与同章节缓存以秒级返回；开启后将重新执行完整报告流水线。
                </p>
              </div>
              <Switch
                checked={forceRefresh}
                onCheckedChange={setForceRefresh}
                disabled={generateMutation.isPending}
                aria-label="忽略缓存强制重新生成"
              />
            </div>
          </div>

          {generateError && (
            <ErrorBanner
              title="报告生成请求未成功"
              message={
                useLlm || isLlmRelatedError(generateError)
                  ? `${generateError} — 外部大模型不可用时，您可关闭「启用 AI 叙事点评」重新生成纯统计报告。`
                  : generateError
              }
              onRetry={() => generateMutation.mutate(undefined)}
            />
          )}

          {generateError && useLlm && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[var(--warning)]/35 bg-[var(--warning-soft)] px-3.5 py-2.5 text-xs text-[var(--warning)]">
              <span>若确认当前外部 LLM 服务不可用，可一键切换为纯统计模式立即重试：</span>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleRetryWithoutLlm}
                disabled={generateMutation.isPending || selectedSections.length === 0 || !activeDatasetId}
              >
                关闭 AI 叙事并重试
              </Button>
            </div>
          )}
        </CardContent>

        <CardFooter className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-subtle)] pt-4">
          <span className="text-xs text-[var(--text-muted)] tabular-nums">
            {selectedSections.length > 0
              ? `已选择 ${selectedSections.length} 个章节 · ${useLlm ? '含 AI 叙事点评' : '纯统计与图表模式'}`
              : '请至少勾选 1 个报告章节'}
          </span>
          <Button
            type="button"
            disabled={
              !activeDatasetId ||
              selectedSections.length === 0 ||
              generateMutation.isPending
            }
            onClick={() => generateMutation.mutate(undefined)}
          >
            {generateMutation.isPending ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                正在提交任务...
              </>
            ) : (
              <>
                <Rocket className="h-4 w-4" />
                异步生成报告
              </>
            )}
          </Button>
        </CardFooter>
      </Card>

      {/* History Report List */}
      <section aria-label="历史生成报告" className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <h2 className="text-base font-semibold text-[var(--text-primary)]">历史报告列表</h2>
            <Badge variant="neutral" className="tabular-nums">
              共 {reports.length} 份
            </Badge>
          </div>
          <span className="text-xs text-[var(--text-muted)]">
            报告 HTML 预览采用沙箱隔离渲染，下载与删除均受当前工作空间鉴权保护
          </span>
        </div>

        {reportsQuery.isLoading ? (
          <PageSkeleton cards={3} rows={2} />
        ) : reportsQuery.isError ? (
          <ErrorBanner
            title="历史报告列表加载失败"
            message={
              reportsQuery.error instanceof ApiError
                ? reportsQuery.error.detail
                : '无法获取历史报告，请稍后重试'
            }
            onRetry={() => void reportsQuery.refetch()}
          />
        ) : reports.length === 0 ? (
          <EmptyState
            icon={<FileText className="h-5 w-5" />}
            title="暂无已生成的分析报告"
            description="在上方勾选所需章节并点击「异步生成报告」，完成后可在此安全预览并导出 PDF / Markdown / HTML。"
          />
        ) : (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {reports.map((report) => {
              const title = report.title || '分析报告';
              const datasetName =
                datasetNameMap.get(report.dataset_id) ||
                (report.dataset_id ? `数据集 #${report.dataset_id.slice(0, 8)}` : '默认数据集');
              const sections = report.sections ?? [];
              const hasHtml = Boolean(report.html_path);
              const hasPdf = Boolean(report.pdf_path);
              const hasMd = Boolean(report.md_path);

              return (
                <Card
                  key={report.id}
                  className="flex flex-col justify-between transition-colors hover:border-[var(--border-strong)]"
                >
                  <CardHeader className="pb-3">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0 space-y-1.5">
                        <CardTitle className="truncate text-base" title={title}>
                          {title}
                        </CardTitle>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Badge variant={report.use_llm ? 'info' : 'neutral'}>
                            {report.use_llm ? 'AI 叙事' : '纯统计'}
                          </Badge>
                          <Badge variant="outline" className="font-mono text-[11px] tabular-nums">
                            #{report.id.slice(0, 8)}
                          </Badge>
                        </div>
                      </div>
                    </div>
                  </CardHeader>

                  <CardContent className="space-y-3 pb-4">
                    <dl className="grid grid-cols-1 gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/70 p-3 text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <dt className="shrink-0 text-[var(--text-muted)]">关联数据集</dt>
                        <dd
                          className="truncate font-medium text-[var(--text-primary)]"
                          title={datasetName}
                        >
                          {datasetName}
                        </dd>
                      </div>
                      <div className="flex items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-2">
                        <dt className="shrink-0 text-[var(--text-muted)]">生成时间</dt>
                        <dd className="text-[var(--text-secondary)] tabular-nums">
                          {formatDateTime(report.created_at)}
                        </dd>
                      </div>
                    </dl>

                    {sections.length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {sections.map((secKey) => (
                          <Badge key={secKey} variant="neutral" className="text-[11px]">
                            {sectionLabelMap.get(secKey) || secKey}
                          </Badge>
                        ))}
                      </div>
                    )}
                  </CardContent>

                  <CardFooter className="flex flex-col gap-2 border-t border-[var(--border-subtle)] pt-3">
                    <div className="flex w-full flex-wrap items-center justify-between gap-2">
                      <Button
                        type="button"
                        variant="default"
                        size="sm"
                        disabled={!hasHtml}
                        title={!hasHtml ? '该报告暂无 HTML 预览文件' : '在安全沙箱中预览 HTML 报告'}
                        onClick={() => setPreviewTarget(report)}
                      >
                        <Eye className="h-3.5 w-3.5" />
                        安全预览
                      </Button>

                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        className="text-[var(--danger)] hover:bg-[var(--danger-soft)] hover:text-[var(--danger)]"
                        onClick={() => setDeleteTarget(report)}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                        删除
                      </Button>
                    </div>

                    <div className="flex w-full flex-wrap items-center gap-1.5">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        className="flex-1"
                        disabled={!hasPdf || downloadingKey !== null}
                        onClick={() => void handleDownload(report, 'pdf')}
                      >
                        {downloadingKey === `${report.id}:pdf` ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Download className="h-3.5 w-3.5" />
                        )}
                        PDF
                      </Button>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        className="flex-1"
                        disabled={!hasMd || downloadingKey !== null}
                        onClick={() => void handleDownload(report, 'md')}
                      >
                        {downloadingKey === `${report.id}:md` ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <FileText className="h-3.5 w-3.5" />
                        )}
                        MD
                      </Button>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        className="flex-1"
                        disabled={!hasHtml || downloadingKey !== null}
                        onClick={() => void handleDownload(report, 'html')}
                      >
                        {downloadingKey === `${report.id}:html` ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <FileCode2 className="h-3.5 w-3.5" />
                        )}
                        HTML
                      </Button>
                    </div>
                  </CardFooter>
                </Card>
              );
            })}
          </div>
        )}
      </section>

      {/* Safe HTML Preview Drawer */}
      <ReportPreviewDrawer
        report={previewTarget}
        datasetName={
          previewTarget
            ? datasetNameMap.get(previewTarget.dataset_id) || previewTarget.dataset_id
            : undefined
        }
        open={Boolean(previewTarget)}
        onOpenChange={(open) => {
          if (!open) setPreviewTarget(null);
        }}
      />

      {/* Delete Confirmation Dialog */}
      <Dialog
        open={Boolean(deleteTarget)}
        onOpenChange={(open) => {
          if (!open && !deleteMutation.isPending) {
            setDeleteTarget(null);
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>确认删除分析报告</DialogTitle>
            <DialogDescription>
              删除后将移除「{deleteTarget?.title || '分析报告'}」（#{deleteTarget?.id.slice(0, 8)}）及其关联导出文件，该操作不可撤销。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={deleteMutation.isPending}
              onClick={() => setDeleteTarget(null)}
            >
              取消
            </Button>
            <Button
              type="button"
              variant="destructive"
              disabled={deleteMutation.isPending || !deleteTarget}
              onClick={() => {
                if (deleteTarget) {
                  deleteMutation.mutate(deleteTarget.id);
                }
              }}
            >
              {deleteMutation.isPending ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  正在删除...
                </>
              ) : (
                '确认删除'
              )}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

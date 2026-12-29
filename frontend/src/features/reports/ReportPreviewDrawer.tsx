import * as React from 'react';
import { useQuery } from '@tanstack/react-query';
import { Download, FileCode2, FileText, Loader2, ShieldCheck } from 'lucide-react';
import { toast } from 'sonner';
import { ApiError, reportsApi, type ReportItem } from '@/api';
import { EmptyState, ErrorBanner } from '@/components/feedback';
import {
  Badge,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  Skeleton,
} from '@/components/ui';
import { formatDateTime } from '@/lib/format';

export type ReportDisplayItem = ReportItem & {
  title?: string;
  cache_key?: string;
};

export interface ReportPreviewDrawerProps {
  report: ReportDisplayItem | null;
  datasetName?: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function ReportPreviewDrawer({
  report,
  datasetName,
  open,
  onOpenChange,
}: ReportPreviewDrawerProps) {
  const [downloadingFormat, setDownloadingFormat] = React.useState<'pdf' | 'md' | 'html' | null>(
    null
  );
  const iframeRef = React.useRef<HTMLIFrameElement | null>(null);

  const handleIframeLoad = React.useCallback(() => {
    const iframe = iframeRef.current;
    const doc = iframe?.contentDocument;
    if (!doc) return;

    const handleDocClick = (event: MouseEvent) => {
      const targetEl = event.target as HTMLElement | null;
      if (!targetEl) return;

      // 移动端/窄抽屉下的目录展开/收起按钮（sandbox 禁脚本，由同源父页接管）
      const toggleBtn = targetEl.closest<HTMLElement>('[data-rpt-toc-toggle]');
      if (toggleBtn) {
        event.preventDefault();
        const nav = toggleBtn.closest('.rpt-toc');
        if (nav) {
          const isOpen = nav.classList.toggle('is-open');
          toggleBtn.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
        }
        return;
      }

      // 拦截所有页内锚点链接，避免 srcDoc iframe 发生相对路径导航导致白屏
      const anchor = targetEl.closest<HTMLAnchorElement>('a[href^="#"], a[data-toc-target]');
      if (!anchor) return;
      event.preventDefault();

      const rawTarget =
        anchor.getAttribute('data-toc-target') ||
        (anchor.getAttribute('href') || '').replace(/^#/, '');
      if (!rawTarget) return;

      const sectionEl = doc.getElementById(rawTarget);
      if (sectionEl) {
        sectionEl.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }

      doc.querySelectorAll('a.rpt-toc-link').forEach((link) => {
        link.classList.toggle('is-active', link === anchor);
      });
    };

    doc.addEventListener('click', handleDocClick);
  }, []);

  const previewQuery = useQuery({
    queryKey: ['reports', 'preview', report?.id ?? 'none'],
    queryFn: () => reportsApi.fetchPreviewHtml(report!.id),
    enabled: open && Boolean(report?.id && report?.html_path),
    staleTime: 60_000,
  });

  const handleDownload = async (format: 'pdf' | 'md' | 'html') => {
    if (!report) return;
    setDownloadingFormat(format);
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
      setDownloadingFormat(null);
    }
  };

  const title = report?.title || '分析报告';

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        side="right"
        className="w-full gap-4 p-6 sm:max-w-3xl lg:max-w-4xl"
      >
        <DialogHeader className="pr-8">
          <div className="flex flex-wrap items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-[var(--success)]" />
            <DialogTitle className="truncate">{title}</DialogTitle>
            {report && (
              <Badge variant={report.use_llm ? 'info' : 'neutral'}>
                {report.use_llm ? 'AI 叙事点评' : '纯统计报告'}
              </Badge>
            )}
          </div>
          <DialogDescription className="flex flex-wrap items-center gap-x-3 gap-y-1 tabular-nums">
            <span>沙箱隔离预览（sandbox=&quot;allow-same-origin&quot;，禁用脚本执行）</span>
            {datasetName && <span>数据集：{datasetName}</span>}
            {report?.created_at && <span>生成时间：{formatDateTime(report.created_at)}</span>}
          </DialogDescription>
        </DialogHeader>

        {report && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-y border-[var(--border-subtle)] py-2.5">
            <span className="font-mono text-xs text-[var(--text-muted)] tabular-nums">
              报告编号 #{report.id.slice(0, 8)}
            </span>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={!report.pdf_path || downloadingFormat !== null}
                onClick={() => void handleDownload('pdf')}
              >
                {downloadingFormat === 'pdf' ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Download className="h-3.5 w-3.5" />
                )}
                下载 PDF
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={!report.md_path || downloadingFormat !== null}
                onClick={() => void handleDownload('md')}
              >
                {downloadingFormat === 'md' ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <FileText className="h-3.5 w-3.5" />
                )}
                下载 MD
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={!report.html_path || downloadingFormat !== null}
                onClick={() => void handleDownload('html')}
              >
                {downloadingFormat === 'html' ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <FileCode2 className="h-3.5 w-3.5" />
                )}
                下载 HTML
              </Button>
            </div>
          </div>
        )}

        <div className="flex min-h-0 flex-1 flex-col">
          {!report ? null : !report.html_path ? (
            <EmptyState
              icon={<FileCode2 className="h-5 w-5" />}
              title="该报告暂无 HTML 预览文件"
              description="当前报告未生成 HTML 产物，您仍可尝试下载其他可用格式文件。"
              className="flex-1"
            />
          ) : previewQuery.isLoading ? (
            <div className="flex flex-1 flex-col gap-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-5">
              <Skeleton className="h-6 w-1/3" />
              <Skeleton className="h-4 w-2/3" />
              <Skeleton className="h-48 w-full" />
              <Skeleton className="h-36 w-full" />
            </div>
          ) : previewQuery.isError ? (
            <ErrorBanner
              title="报告预览加载失败"
              message={
                previewQuery.error instanceof ApiError
                  ? previewQuery.error.detail
                  : '无法获取报告 HTML 内容，请稍后重试'
              }
              onRetry={() => void previewQuery.refetch()}
            />
          ) : (
            <iframe
              ref={iframeRef}
              onLoad={handleIframeLoad}
              sandbox="allow-same-origin"
              srcDoc={previewQuery.data ?? ''}
              title="分析报告安全预览"
              className="h-full min-h-[420px] w-full flex-1 rounded-lg border border-[var(--border-subtle)] bg-white"
            />
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

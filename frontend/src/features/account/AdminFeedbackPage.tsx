import * as React from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  CheckCircle2,
  Code2,
  MessageSquareWarning,
  RefreshCw,
  Search,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
} from 'lucide-react';
import { toast } from 'sonner';
import {
  ApiError,
  feedbackApi,
  queryKeys,
  type AdminFeedbackItem,
} from '@/api';
import { EmptyState, ErrorBanner, PageHeader, PageSkeleton } from '@/components/feedback';
import {
  Badge,
  Button,
  Card,
  CardContent,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Textarea,
} from '@/components/ui';
import { cn } from '@/lib/cn';
import { formatDateTime } from '@/lib/format';
import { getRouteLayerMeta, routeToneToBadgeVariant } from '@/lib/routeLabels';

const PACK_LABELS: Record<string, string> = {
  builtin: '内置 5 表',
  olist: 'Olist 9 表',
  custom: '上传宽表',
};

function getErrorMessage(err: unknown, fallback = '操作失败'): string {
  if (err instanceof ApiError) return err.detail;
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}

export function AdminFeedbackPage() {
  const queryClient = useQueryClient();

  const [statusFilter, setStatusFilter] = React.useState<'pending' | 'resolved' | 'all'>('pending');
  const [ratingFilter, setRatingFilter] = React.useState<'down' | 'up' | 'all'>('down');
  const [search, setSearch] = React.useState('');

  const [target, setTarget] = React.useState<AdminFeedbackItem | null>(null);
  const [title, setTitle] = React.useState('');
  const [questionPattern, setQuestionPattern] = React.useState('');
  const [aliasesText, setAliasesText] = React.useState('');
  const [correctedSql, setCorrectedSql] = React.useState('');
  const [description, setDescription] = React.useState('');
  const [promoteToVerified, setPromoteToVerified] = React.useState(true);
  const [bindToDataset, setBindToDataset] = React.useState(false);
  const [resolveError, setResolveError] = React.useState('');

  const feedbackQuery = useQuery({
    queryKey: queryKeys.account.adminFeedback(statusFilter, ratingFilter, 'all'),
    queryFn: async () =>
      (
        await feedbackApi.adminList({
          status: statusFilter,
          rating: ratingFilter,
          limit: 100,
        })
      ).feedback,
  });

  const resolveMutation = useMutation({
    mutationFn: async (vars: {
      feedbackId: string;
      corrected_sql?: string;
      promote_to_verified: boolean;
      title?: string;
      question_pattern?: string;
      aliases?: string[];
      description?: string;
      bind_to_dataset?: boolean;
    }) => {
      const { feedbackId, ...payload } = vars;
      return feedbackApi.adminResolve(feedbackId, payload);
    },
    onSuccess: async (res) => {
      setTarget(null);
      setResolveError('');
      await queryClient.invalidateQueries({ queryKey: ['admin', 'feedback'] });
      if (res.verified_query) {
        toast.success('已标记为已处理，并一键沉淀入 Verified Queries');
      } else {
        toast.success('已标记该反馈为已处理');
      }
    },
    onError: (err) => {
      const msg = getErrorMessage(err, '处理失败');
      setResolveError(msg);
      toast.error(msg);
    },
  });

  const items = feedbackQuery.data ?? [];

  const filteredItems = React.useMemo(() => {
    const kw = search.trim().toLowerCase();
    if (!kw) return items;
    return items.filter((item) => {
      return (
        item.question_text.toLowerCase().includes(kw) ||
        (item.original_sql || '').toLowerCase().includes(kw) ||
        (item.reason || '').toLowerCase().includes(kw) ||
        (item.username || '').toLowerCase().includes(kw) ||
        (item.route_layer || '').toLowerCase().includes(kw)
      );
    });
  }, [items, search]);

  const openResolveDialog = (row: AdminFeedbackItem) => {
    setTarget(row);
    setTitle(row.question_text.slice(0, 60));
    setQuestionPattern(row.question_text);
    setAliasesText('');
    setCorrectedSql(row.corrected_sql || row.original_sql || '');
    setDescription(row.expected_note || row.reason || '');
    setPromoteToVerified(row.rating === 'down');
    setBindToDataset(row.schema_pack === 'custom');
    setResolveError('');
  };

  const handleConfirmResolve = (e: React.FormEvent) => {
    e.preventDefault();
    if (!target) return;
    setResolveError('');

    const cleanSql = correctedSql.trim();
    if (promoteToVerified && !cleanSql) {
      setResolveError('勾选沉淀为 Verified Query 时，必须填写合法的只读 SQL');
      return;
    }

    const aliases = aliasesText
      .split(/[,\n，]+/)
      .map((s) => s.trim())
      .filter(Boolean);

    resolveMutation.mutate({
      feedbackId: target.id,
      corrected_sql: cleanSql || undefined,
      promote_to_verified: promoteToVerified,
      title: title.trim() || undefined,
      question_pattern: questionPattern.trim() || undefined,
      aliases,
      description: description.trim() || undefined,
      bind_to_dataset: bindToDataset,
    });
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="问答反馈 / Badcase 管理"
        description="管理员专用：审查用户点踩与原因、修正只读 SQL 并一键沉淀入 Verified Queries"
        badge={
          <Badge variant="neutral" className="tabular-nums">
            <MessageSquareWarning className="h-3 w-3" />共 {filteredItems.length} 条记录
          </Badge>
        }
        actions={
          <Button
            variant="outline"
            size="sm"
            onClick={() => void feedbackQuery.refetch()}
            disabled={feedbackQuery.isFetching}
          >
            <RefreshCw className={cn('h-3.5 w-3.5', feedbackQuery.isFetching && 'animate-spin')} />
            刷新
          </Button>
        }
      />

      {/* 筛选栏 */}
      <Card>
        <CardContent className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)]/50 p-0.5 text-xs">
              {(
                [
                  { key: 'pending', label: '待处理' },
                  { key: 'resolved', label: '已处理' },
                  { key: 'all', label: '全部状态' },
                ] as const
              ).map((opt) => (
                <button
                  key={opt.key}
                  type="button"
                  onClick={() => setStatusFilter(opt.key)}
                  className={cn(
                    'rounded-md px-2.5 py-1 font-medium transition-colors cursor-pointer',
                    statusFilter === opt.key
                      ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs'
                      : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
                  )}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <div className="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)]/50 p-0.5 text-xs">
              {(
                [
                  { key: 'down', label: '仅看有误' },
                  { key: 'up', label: '仅看准确' },
                  { key: 'all', label: '全部评价' },
                ] as const
              ).map((opt) => (
                <button
                  key={opt.key}
                  type="button"
                  onClick={() => setRatingFilter(opt.key)}
                  className={cn(
                    'rounded-md px-2.5 py-1 font-medium transition-colors cursor-pointer',
                    ratingFilter === opt.key
                      ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs'
                      : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
                  )}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <div className="relative w-full sm:w-64">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[var(--text-muted)]" />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="搜索问题、SQL、原因或用户…"
              className="pl-9"
            />
          </div>
        </CardContent>
      </Card>

      {feedbackQuery.isLoading ? (
        <PageSkeleton cards={0} rows={5} />
      ) : feedbackQuery.isError ? (
        <ErrorBanner
          title="加载问答反馈失败"
          message={getErrorMessage(feedbackQuery.error, '无法获取反馈列表')}
          onRetry={() => void feedbackQuery.refetch()}
        />
      ) : filteredItems.length === 0 ? (
        <EmptyState
          icon={<CheckCircle2 className="h-5 w-5 text-[var(--success)]" />}
          title="暂无符合条件的反馈记录"
          description="当前筛选条件下没有待处理的 Badcase 或问答反馈。"
          action={
            statusFilter !== 'all' || ratingFilter !== 'all' || search.trim() ? (
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  setStatusFilter('all');
                  setRatingFilter('all');
                  setSearch('');
                }}
              >
                查看全部记录
              </Button>
            ) : undefined
          }
        />
      ) : (
        <Card>
          <CardContent className="p-0">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>原问题 / 原因</TableHead>
                  <TableHead>路由 / 语义包</TableHead>
                  <TableHead>原 SQL</TableHead>
                  <TableHead>反馈人 / 时间</TableHead>
                  <TableHead>状态</TableHead>
                  <TableHead className="text-right">操作</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {filteredItems.map((row) => {
                  const routeMeta = getRouteLayerMeta(row.route_layer);
                  return (
                    <TableRow key={row.id}>
                      <TableCell className="max-w-[300px] align-top">
                        <div className="space-y-1">
                          <div className="flex items-start gap-1.5 font-medium text-[var(--text-primary)]">
                            {row.rating === 'down' ? (
                              <ThumbsDown className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--danger)]" />
                            ) : (
                              <ThumbsUp className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--success)]" />
                            )}
                            <span className="break-words">{row.question_text}</span>
                          </div>
                          {row.reason && (
                            <div className="text-xs text-[var(--danger)] break-words">
                              原因：{row.reason}
                            </div>
                          )}
                          {row.expected_note && (
                            <div className="text-[11px] text-[var(--text-muted)] break-words">
                              期望：{row.expected_note}
                            </div>
                          )}
                        </div>
                      </TableCell>
                      <TableCell className="align-top whitespace-nowrap">
                        <div className="flex flex-col items-start gap-1">
                          <Badge
                            variant={routeToneToBadgeVariant(routeMeta.tone)}
                            className="text-[10px]"
                          >
                            {routeMeta.shortLabel}
                          </Badge>
                          <Badge variant="outline" className="text-[10px]">
                            {PACK_LABELS[row.schema_pack] || row.schema_pack}
                          </Badge>
                        </div>
                      </TableCell>
                      <TableCell className="max-w-[260px] align-top">
                        {row.original_sql ? (
                          <pre className="max-h-20 overflow-auto rounded border border-[var(--border-subtle)] bg-[var(--bg-elevated)]/60 p-1.5 font-mono text-[10px] leading-snug text-[var(--text-secondary)]">
                            {row.original_sql}
                          </pre>
                        ) : (
                          <span className="text-xs text-[var(--text-muted)]">—</span>
                        )}
                      </TableCell>
                      <TableCell className="align-top whitespace-nowrap text-xs">
                        <div className="font-medium text-[var(--text-secondary)]">
                          @{row.username || 'unknown'}
                        </div>
                        <div className="text-[11px] text-[var(--text-muted)] tabular-nums">
                          {formatDateTime(row.updated_at || row.created_at)}
                        </div>
                      </TableCell>
                      <TableCell className="align-top whitespace-nowrap">
                        <div className="flex flex-col items-start gap-1">
                          <Badge variant={row.status === 'resolved' ? 'success' : 'warning'}>
                            {row.status === 'resolved' ? '已处理' : '待处理'}
                          </Badge>
                          {row.verified_query_id && (
                            <Badge variant="info" className="gap-1 text-[10px]">
                              <Sparkles className="h-2.5 w-2.5" />
                              已沉淀模板
                            </Badge>
                          )}
                        </div>
                      </TableCell>
                      <TableCell className="align-top text-right whitespace-nowrap">
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => openResolveDialog(row)}
                          className="gap-1.5"
                        >
                          <Code2 className="h-3.5 w-3.5" />
                          {row.status === 'resolved' ? '查看/再沉淀' : '修正 / 入库'}
                        </Button>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}

      {/* 修正 SQL & 一键沉淀 Verified Queries 弹窗 */}
      <Dialog
        open={Boolean(target)}
        onOpenChange={(open) => {
          if (!open) {
            setTarget(null);
            setResolveError('');
          }
        }}
      >
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle>修正 Badcase 并沉淀模板</DialogTitle>
            <DialogDescription>
              修正后的 SQL 将经只读安全护栏校验；勾选沉淀后将写入原工作空间与语义包对应的 Verified Queries。
            </DialogDescription>
          </DialogHeader>

          {target && (
            <form onSubmit={handleConfirmResolve} className="mt-2 space-y-3">
              <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)]/50 p-3 text-xs space-y-1">
                <div>
                  <span className="text-[var(--text-muted)]">原问题：</span>
                  <span className="font-medium text-[var(--text-primary)]">
                    {target.question_text}
                  </span>
                </div>
                {target.reason && (
                  <div className="text-[var(--danger)]">用户原因：{target.reason}</div>
                )}
                {target.expected_note && (
                  <div className="text-[var(--text-secondary)]">
                    期望口径：{target.expected_note}
                  </div>
                )}
                <div className="text-[var(--text-muted)]">
                  工作空间：{target.workspace_name || target.workspace_id} · 语义包：
                  {PACK_LABELS[target.schema_pack] || target.schema_pack}
                </div>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div className="space-y-1">
                  <label className="text-xs font-medium text-[var(--text-secondary)]">
                    模板名称
                  </label>
                  <Input
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="如：有效订单月度 GMV"
                    disabled={resolveMutation.isPending}
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium text-[var(--text-secondary)]">
                    同义问法（逗号或换行分隔）
                  </label>
                  <Input
                    value={aliasesText}
                    onChange={(e) => setAliasesText(e.target.value)}
                    placeholder="可选，如：本月有效销售额，已送达 GMV"
                    disabled={resolveMutation.isPending}
                  />
                </div>
              </div>

              <div className="space-y-1">
                <label className="text-xs font-medium text-[var(--text-secondary)]">
                  标准问法（用于 L0 Verified Query 匹配）
                </label>
                <Input
                  value={questionPattern}
                  onChange={(e) => setQuestionPattern(e.target.value)}
                  disabled={resolveMutation.isPending}
                />
              </div>

              <div className="space-y-1">
                <label className="text-xs font-medium text-[var(--text-secondary)]">
                  修正后的只读 SQL（SELECT / WITH）
                </label>
                <Textarea
                  value={correctedSql}
                  onChange={(e) => setCorrectedSql(e.target.value)}
                  rows={5}
                  placeholder="SELECT ..."
                  className="font-mono text-xs"
                  disabled={resolveMutation.isPending}
                />
              </div>

              <div className="space-y-1">
                <label className="text-xs font-medium text-[var(--text-secondary)]">
                  备注说明（可选）
                </label>
                <Input
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="说明修正口径原因"
                  disabled={resolveMutation.isPending}
                />
              </div>

              <div className="flex flex-col gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)]/40 p-3 text-xs">
                <label className="inline-flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={promoteToVerified}
                    onChange={(e) => setPromoteToVerified(e.target.checked)}
                    className="h-4 w-4 rounded border-[var(--border-strong)] accent-[var(--accent)]"
                  />
                  <span className="font-medium text-[var(--text-primary)]">
                    一键沉淀入 Verified Queries（原工作空间下次提问直接命中 L0）
                  </span>
                </label>
                {promoteToVerified && target.dataset_id && (
                  <label className="inline-flex items-center gap-2 pl-6 text-[var(--text-secondary)] cursor-pointer">
                    <input
                      type="checkbox"
                      checked={bindToDataset}
                      onChange={(e) => setBindToDataset(e.target.checked)}
                      className="h-3.5 w-3.5 rounded border-[var(--border-strong)] accent-[var(--accent)]"
                    />
                    <span>仅绑定该特定数据集（{target.dataset_name || target.dataset_id}）</span>
                  </label>
                )}
              </div>

              {resolveError && (
                <div
                  role="alert"
                  className="rounded-lg border border-[var(--danger)]/30 bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)]"
                >
                  {resolveError}
                </div>
              )}

              <DialogFooter>
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setTarget(null)}
                  disabled={resolveMutation.isPending}
                >
                  取消
                </Button>
                <Button type="submit" disabled={resolveMutation.isPending}>
                  {resolveMutation.isPending
                    ? '提交中…'
                    : promoteToVerified
                      ? '沉淀入库并标记已处理'
                      : '仅标记已处理'}
                </Button>
              </DialogFooter>
            </form>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}

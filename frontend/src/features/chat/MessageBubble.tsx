import * as React from 'react';
import { Link } from 'react-router-dom';
import { Bot, Check, FileText, ArrowUpRight, Loader2, ThumbsDown, ThumbsUp, User } from 'lucide-react';
import ReactMarkdown, {
  defaultUrlTransform,
  type Components,
  type UrlTransform,
} from 'react-markdown';
import remarkGfm from 'remark-gfm';
import type {
  ChatMessage,
  ChatStreamStageEvent,
  ChatStreamStageStep,
  FeedbackRating,
  MessageFeedbackItem,
} from '@/api/types';
import { Badge, Button, Input, Textarea } from '@/components/ui';
import { cn } from '@/lib/cn';
import { formatDateTime } from '@/lib/format';
import {
  deriveRouteLayerFromTrace,
  getRouteLayerMeta,
  routeToneToBadgeVariant,
} from '@/lib/routeLabels';
import { ReasoningPanel } from './ReasoningPanel';

const DATA_IMAGE_RE = /^data:image\/(png|jpeg|webp|gif);base64,/i;
const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2})/;

const safeUrlTransform: UrlTransform = (url, key, node) => {
  if (key === 'src' && node.tagName === 'img' && DATA_IMAGE_RE.test(url)) {
    return url;
  }
  return defaultUrlTransform(url);
};

function formatMessageTime(value?: string): string | null {
  if (!value) return null;
  const trimmed = value.trim();
  if (!trimmed) return null;
  if (ISO_DATE_RE.test(trimmed) && !Number.isNaN(Date.parse(trimmed))) {
    return formatDateTime(trimmed);
  }
  return trimmed;
}

const markdownComponents: Components = {
  h1: ({ children }) => (
    <h1 className="mt-3 mb-2 text-base font-semibold text-[var(--text-primary)] first:mt-0">
      {children}
    </h1>
  ),
  h2: ({ children }) => (
    <h2 className="mt-3 mb-1.5 text-sm font-semibold text-[var(--text-primary)] first:mt-0">
      {children}
    </h2>
  ),
  h3: ({ children }) => (
    <h3 className="mt-2.5 mb-1 text-sm font-medium text-[var(--text-primary)] first:mt-0">
      {children}
    </h3>
  ),
  p: ({ children }) => (
    <p className="my-2 text-sm leading-relaxed text-[var(--text-primary)] first:mt-0 last:mb-0">
      {children}
    </p>
  ),
  ul: ({ children }) => (
    <ul className="my-2 list-disc space-y-1 pl-5 text-sm leading-relaxed text-[var(--text-primary)]">
      {children}
    </ul>
  ),
  ol: ({ children }) => (
    <ol className="my-2 list-decimal space-y-1 pl-5 text-sm leading-relaxed text-[var(--text-primary)]">
      {children}
    </ol>
  ),
  li: ({ children }) => <li className="leading-relaxed">{children}</li>,
  blockquote: ({ children }) => (
    <blockquote className="my-2.5 border-l-2 border-[var(--accent)] bg-[var(--bg-elevated)]/50 px-3 py-1.5 text-xs text-[var(--text-secondary)]">
      {children}
    </blockquote>
  ),
  hr: () => <hr className="my-3 border-[var(--border-subtle)]" />,
  a: ({ href, children }) => (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="font-medium text-[var(--accent)] underline underline-offset-2 hover:text-[var(--accent-hover)]"
    >
      {children}
    </a>
  ),
  pre: ({ children }) => (
    <pre className="my-2.5 overflow-x-auto rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-3 text-xs leading-relaxed text-[var(--text-primary)] [&_code]:bg-transparent [&_code]:p-0 [&_code]:text-xs">
      {children}
    </pre>
  ),
  code: ({ className, children }) => (
    <code
      className={cn(
        'rounded bg-[var(--bg-elevated)] px-1.5 py-0.5 font-mono text-[12px] text-[var(--text-primary)]',
        className
      )}
    >
      {children}
    </code>
  ),
  table: ({ children }) => (
    <div className="my-3 overflow-x-auto rounded-lg border border-[var(--border-subtle)]">
      <table className="w-full border-collapse text-left text-xs tabular-nums">
        {children}
      </table>
    </div>
  ),
  thead: ({ children }) => (
    <thead className="border-b border-[var(--border-subtle)] bg-[var(--bg-elevated)]/70">
      {children}
    </thead>
  ),
  th: ({ children }) => (
    <th className="whitespace-nowrap px-3 py-2 font-semibold text-[var(--text-secondary)]">
      {children}
    </th>
  ),
  td: ({ children }) => (
    <td className="border-t border-[var(--border-subtle)] px-3 py-2 text-[var(--text-primary)]">
      {children}
    </td>
  ),
  img: ({ src, alt }) => (
    <img
      src={src}
      alt={alt || '诊断分析图表'}
      loading="lazy"
      className="my-3 max-h-[420px] max-w-full rounded-lg border border-[var(--border-subtle)] bg-white object-contain p-1"
    />
  ),
};

const QUICK_BADCASE_REASONS = [
  'SQL 口径有误',
  '维度/筛选值错误',
  '指标理解偏差',
  '结果缺失或截断',
];

export interface MessageBubbleProps {
  message: ChatMessage;
  feedback?: MessageFeedbackItem | null;
  isSubmittingFeedback?: boolean;
  onSubmitFeedback?: (payload: {
    messageId: string;
    rating: FeedbackRating;
    reason?: string;
    expected_note?: string;
  }) => Promise<void>;
}

export function MessageBubble({
  message,
  feedback,
  isSubmittingFeedback = false,
  onSubmitFeedback,
}: MessageBubbleProps) {
  const [reasonOpen, setReasonOpen] = React.useState(false);
  const [reasonText, setReasonText] = React.useState(feedback?.reason || '');
  const [expectedNote, setExpectedNote] = React.useState(feedback?.expected_note || '');

  React.useEffect(() => {
    setReasonText(feedback?.reason || '');
    setExpectedNote(feedback?.expected_note || '');
  }, [feedback?.reason, feedback?.expected_note, feedback?.id]);

  const isUser = message.role === 'user';
  const timeStr = formatMessageTime(message.created_at);

  if (isUser) {
    return (
      <div className="flex justify-end">
        <div className="flex max-w-[85%] items-start gap-2.5 sm:max-w-[75%]">
          <div className="rounded-2xl rounded-tr-sm bg-[var(--accent)] px-4 py-2.5 text-sm leading-relaxed text-[var(--accent-foreground)] shadow-xs">
            <div className="whitespace-pre-wrap break-words">{message.content}</div>
            {timeStr && (
              <div className="mt-1 text-right text-[10px] opacity-75 tabular-nums">
                {timeStr}
              </div>
            )}
          </div>
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[var(--accent-soft)] text-[var(--accent)]">
            <User className="h-4 w-4" />
          </div>
        </div>
      </div>
    );
  }

  const routeLayer =
    message.route_layer ??
    deriveRouteLayerFromTrace(message.tool_trace, message.short_circuited);
  const routeMeta = getRouteLayerMeta(routeLayer);

  return (
    <div className="flex justify-start">
      <div className="flex w-full max-w-full items-start gap-2.5 sm:max-w-[92%]">
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--accent)]">
          <Bot className="h-4 w-4" />
        </div>

        <div className="min-w-0 flex-1 rounded-2xl rounded-tl-sm border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-3 shadow-xs">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-semibold text-[var(--text-primary)]">
                AI 数据分析助手
              </span>
              <Badge
                variant={routeToneToBadgeVariant(routeMeta.tone)}
                title={routeMeta.description}
              >
                {routeMeta.label}
              </Badge>
            </div>
            {timeStr && (
              <span className="text-[11px] text-[var(--text-muted)] tabular-nums">
                {timeStr}
              </span>
            )}
          </div>

          <div className="min-w-0 break-words">
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              urlTransform={safeUrlTransform}
              components={markdownComponents}
            >
              {message.content || ''}
            </ReactMarkdown>
          </div>

          <ReasoningPanel
            routeLayer={routeLayer}
            routeDetail={message.route_detail}
            routerSource={message.router_source}
            sqlUsed={message.sql_used}
            toolTrace={message.tool_trace}
            shortCircuited={message.short_circuited}
          />

          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-2">
            <div className="flex flex-wrap items-center gap-2">
              {message.id && onSubmitFeedback ? (
                <div className="inline-flex items-center gap-1">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={isSubmittingFeedback}
                    onClick={() => {
                      setReasonOpen(false);
                      void onSubmitFeedback({ messageId: message.id!, rating: 'up' });
                    }}
                    className={cn(
                      'h-7 gap-1 px-2 text-xs',
                      feedback?.rating === 'up'
                        ? 'bg-[var(--success-soft)] text-[var(--success)] hover:bg-[var(--success-soft)]'
                        : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
                    )}
                    aria-label="标记为准确"
                  >
                    <ThumbsUp className="h-3.5 w-3.5" />
                    准确
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={isSubmittingFeedback}
                    onClick={() => setReasonOpen((v) => !v)}
                    className={cn(
                      'h-7 gap-1 px-2 text-xs',
                      feedback?.rating === 'down'
                        ? 'bg-[var(--danger-soft)] text-[var(--danger)] hover:bg-[var(--danger-soft)]'
                        : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
                    )}
                    aria-label="标记为有误"
                  >
                    <ThumbsDown className="h-3.5 w-3.5" />
                    有误
                  </Button>
                  {feedback?.status === 'resolved' && feedback.verified_query_id && (
                    <Badge variant="success" className="px-1.5 py-0 text-[10px]">
                      已沉淀模板
                    </Badge>
                  )}
                </div>
              ) : (
                <span className="text-[11px] text-[var(--text-muted)]">
                  数据结论仅基于当前所选数据集只读查询结果
                </span>
              )}
            </div>
            <Link
              to="/reports"
              className="inline-flex items-center gap-1 text-xs font-medium text-[var(--accent)] transition-colors hover:text-[var(--accent-hover)]"
            >
              <FileText className="h-3.5 w-3.5" />
              去报告中心生成报告
              <ArrowUpRight className="h-3 w-3" />
            </Link>
          </div>

          {message.id && onSubmitFeedback && reasonOpen && (
            <div className="mt-2.5 rounded-lg border border-[var(--danger)]/25 bg-[var(--bg-elevated)]/60 p-3 space-y-2.5">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-[11px] font-medium text-[var(--text-secondary)]">
                  常见原因：
                </span>
                {QUICK_BADCASE_REASONS.map((chip) => {
                  const selected = reasonText.includes(chip);
                  return (
                    <button
                      key={chip}
                      type="button"
                      onClick={() =>
                        setReasonText((prev) =>
                          prev.includes(chip) ? prev : prev.trim() ? `${prev.trim()}；${chip}` : chip
                        )
                      }
                      className={cn(
                        'rounded-full border px-2 py-0.5 text-[11px] transition-colors cursor-pointer',
                        selected
                          ? 'border-[var(--danger)]/40 bg-[var(--danger-soft)] text-[var(--danger)]'
                          : 'border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:border-[var(--border-strong)]'
                      )}
                    >
                      {chip}
                    </button>
                  );
                })}
              </div>
              <Textarea
                value={reasonText}
                onChange={(e) => setReasonText(e.target.value)}
                placeholder="请简述回答哪里不准确（可选）…"
                rows={2}
                maxLength={2000}
                className="min-h-[54px] text-xs"
              />
              <Input
                value={expectedNote}
                onChange={(e) => setExpectedNote(e.target.value)}
                placeholder="期望口径或参考 SQL 备注（可选）"
                maxLength={2000}
                className="h-8 text-xs"
              />
              <div className="flex items-center justify-end gap-2">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => setReasonOpen(false)}
                  disabled={isSubmittingFeedback}
                  className="h-7 text-xs"
                >
                  取消
                </Button>
                <Button
                  type="button"
                  size="sm"
                  disabled={isSubmittingFeedback}
                  onClick={async () => {
                    await onSubmitFeedback({
                      messageId: message.id!,
                      rating: 'down',
                      reason: reasonText.trim() || undefined,
                      expected_note: expectedNote.trim() || undefined,
                    });
                    setReasonOpen(false);
                  }}
                  className="h-7 text-xs"
                >
                  {isSubmittingFeedback ? '提交中…' : '提交反馈'}
                </Button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

const STREAM_PHASES: Array<{ key: 'route' | 'data' | 'verify' | 'generate'; label: string }> = [
  { key: 'route', label: '路由判定' },
  { key: 'data', label: '检索/查数' },
  { key: 'verify', label: '校验口径' },
  { key: 'generate', label: '生成回答' },
];

function mapStageToPhaseIndex(step?: ChatStreamStageStep | null): number {
  switch (step) {
    case 'routing':
      return 0;
    case 'rag_search':
    case 'sql_query':
    case 'diagnosis':
    case 'ml_tool':
      return 1;
    case 'verifying':
      return 2;
    case 'generating':
      return 3;
    default:
      return 0;
  }
}

export interface StreamingMessageBubbleProps {
  content: string;
  stage: ChatStreamStageEvent | null;
}

export function StreamingMessageBubble({ content, stage }: StreamingMessageBubbleProps) {
  const activeIdx = mapStageToPhaseIndex(stage?.step);

  return (
    <div className="flex justify-start">
      <div className="flex w-full max-w-full items-start gap-2.5 sm:max-w-[92%]">
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-[var(--accent)]/40 bg-[var(--accent-soft)] text-[var(--accent)]">
          <Bot className="h-4 w-4" />
        </div>

        <div className="min-w-0 flex-1 rounded-2xl rounded-tl-sm border border-[var(--accent)]/30 bg-[var(--bg-surface)] px-4 py-3 shadow-xs space-y-3">
          {/* 实时阶段进度条 */}
          <div className="space-y-2 border-b border-[var(--border-subtle)] pb-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Loader2 className="h-3.5 w-3.5 animate-spin text-[var(--accent)]" />
                <span className="text-xs font-medium text-[var(--text-primary)]">
                  {stage?.label || '正在路由意图与选择工具…'}
                </span>
              </div>
              {stage?.source && (
                <Badge variant="info" className="px-2 py-0 text-[10px]">
                  {stage.detail || stage.source}
                </Badge>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              {STREAM_PHASES.map((phase, idx) => {
                const isDone = idx < activeIdx;
                const isActive = idx === activeIdx;
                return (
                  <div
                    key={phase.key}
                    className={cn(
                      'inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium transition-colors',
                      isDone && 'border-[var(--success)]/30 bg-[var(--success-soft)] text-[var(--success)]',
                      isActive && 'border-[var(--accent)]/40 bg-[var(--accent-soft)] text-[var(--accent)]',
                      !isDone && !isActive && 'border-[var(--border-subtle)] bg-[var(--bg-elevated)]/40 text-[var(--text-muted)]'
                    )}
                  >
                    {isDone ? (
                      <Check className="h-2.5 w-2.5" />
                    ) : isActive ? (
                      <span className="h-1.5 w-1.5 rounded-full bg-[var(--accent)] animate-pulse" />
                    ) : (
                      <span className="h-1.5 w-1.5 rounded-full bg-[var(--border-strong)]" />
                    )}
                    {phase.label}
                  </div>
                );
              })}
            </div>
          </div>

          {/* 实时 Markdown 增量渲染 */}
          {content ? (
            <div className="min-w-0 break-words">
              <ReactMarkdown
                remarkPlugins={[remarkGfm]}
                urlTransform={safeUrlTransform}
                components={markdownComponents}
              >
                {content}
              </ReactMarkdown>
              <span
                aria-hidden="true"
                className="ml-0.5 inline-block h-3.5 w-1.5 align-middle bg-[var(--accent)] animate-pulse rounded-[1px]"
              />
            </div>
          ) : (
            <div className="text-xs text-[var(--text-muted)]">
              正在准备回答内容，请稍候（可随时点击「停止生成」）…
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

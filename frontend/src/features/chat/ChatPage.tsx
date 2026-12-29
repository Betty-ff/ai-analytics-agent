import * as React from 'react';
import {
  Link,
  useLocation,
  useNavigate,
  useParams,
  useSearchParams,
} from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  CornerDownLeft,
  FileText,
  History,
  MessageSquareText,
  Send,
  Sparkles,
  Square,
  X,
} from 'lucide-react';
import { toast } from 'sonner';
import { ApiError, chatApi, feedbackApi, queryKeys } from '@/api';
import { StreamFallbackError } from '@/api/chat';
import type {
  ChatAskResponse,
  ChatMessage,
  ChatStreamStageEvent,
  FeedbackRating,
} from '@/api/types';
import { useDataset } from '@/app/DatasetContext';
import { ErrorBanner, PageHeader } from '@/components/feedback';
import {
  Badge,
  Button,
  buttonVariants,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  Skeleton,
  Textarea,
} from '@/components/ui';
import { cn } from '@/lib/cn';
import { ConversationSidebar } from './ConversationSidebar';
import { MessageBubble, StreamingMessageBubble } from './MessageBubble';
import { PromptSuggestions } from './PromptSuggestions';

const PACK_LABELS: Record<string, string> = {
  builtin: '内置 5 表',
  olist: 'Olist 9 表',
  custom: '上传宽表',
};

interface LiveTurnMeta {
  route_layer?: ChatAskResponse['route_layer'];
  route_detail?: ChatAskResponse['route_detail'];
  router_source?: ChatAskResponse['router_source'];
  short_circuited?: boolean;
}

function buildDegradationNotice(err: unknown): {
  title: string;
  message: string;
  isLlmOrNetwork: boolean;
} {
  const raw = err instanceof Error ? err.message : '请求失败，请稍后重试';
  const lower = raw.toLowerCase();
  const isLlmOrNetwork =
    err instanceof ApiError
      ? err.status >= 500 ||
        lower.includes('llm') ||
        lower.includes('openai') ||
        lower.includes('api_key') ||
        lower.includes('apikey') ||
        lower.includes('timeout') ||
        lower.includes('connect') ||
        lower.includes('模型')
      : true;

  if (isLlmOrNetwork) {
    return {
      title: '外部大模型暂不可用或请求超时',
      message: `${raw}。您的输入已保留，可直接重试；经营总览看板、数据管理与非 AI 报告功能仍可正常使用。`,
      isLlmOrNetwork: true,
    };
  }
  return {
    title: '问数请求未能完成',
    message: raw,
    isLlmOrNetwork: false,
  };
}

export function ChatPage() {
  const { conversationId } = useParams<{ conversationId?: string }>();
  const [searchParams] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { datasets, activeDatasetId, activeDataset } = useDataset();

  const [input, setInput] = React.useState('');
  const [mobileSidebarOpen, setMobileSidebarOpen] = React.useState(false);
  const [showCompactSuggestions, setShowCompactSuggestions] = React.useState(false);
  const [pendingQuestion, setPendingQuestion] = React.useState<string | null>(null);
  const [isStreaming, setIsStreaming] = React.useState(false);
  const [streamingContent, setStreamingContent] = React.useState('');
  const [streamingStage, setStreamingStage] = React.useState<ChatStreamStageEvent | null>(null);
  const [askError, setAskError] = React.useState<ReturnType<typeof buildDegradationNotice> | null>(
    null
  );
  const [liveMetaMap, setLiveMetaMap] = React.useState<Record<string, LiveTurnMeta>>({});

  const textareaRef = React.useRef<HTMLTextAreaElement>(null);
  const messagesEndRef = React.useRef<HTMLDivElement>(null);
  const appliedLocationKeyRef = React.useRef<string | null>(null);
  const abortControllerRef = React.useRef<AbortController | null>(null);
  const streamRunIdRef = React.useRef(0);
  const pendingQuestionRef = React.useRef<string | null>(null);

  const cancelActiveStream = React.useCallback(
    (restoreInput: boolean) => {
      if (!abortControllerRef.current) return;
      const questionToRestore = pendingQuestionRef.current;
      streamRunIdRef.current += 1;
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
      pendingQuestionRef.current = null;
      setIsStreaming(false);
      setPendingQuestion(null);
      setStreamingContent('');
      setStreamingStage(null);
      if (restoreInput && questionToRestore) {
        setInput((prev) => prev || questionToRestore);
        toast.info('已停止生成，您的输入已保留');
        window.requestAnimationFrame(() => textareaRef.current?.focus());
      }
    },
    []
  );

  // Abort active stream on unmount
  React.useEffect(() => {
    return () => {
      abortControllerRef.current?.abort();
      abortControllerRef.current = null;
    };
  }, []);

  // Prefill & focus from ?q= without auto-sending
  React.useEffect(() => {
    const q = searchParams.get('q');
    if (q && appliedLocationKeyRef.current !== location.key) {
      appliedLocationKeyRef.current = location.key;
      setInput(q);
      window.requestAnimationFrame(() => {
        const el = textareaRef.current;
        if (el) {
          el.focus();
          const len = el.value.length;
          el.setSelectionRange(len, len);
        }
      });
    }
  }, [searchParams, location.key]);

  const conversationsQuery = useQuery({
    queryKey: queryKeys.chat.conversations,
    queryFn: async () => (await chatApi.listConversations()).conversations,
  });

  const messagesQuery = useQuery({
    queryKey: queryKeys.chat.messages(conversationId ?? '__none__'),
    queryFn: async () => (await chatApi.getMessages(conversationId!)).messages,
    enabled: Boolean(conversationId),
  });

  const feedbackQuery = useQuery({
    queryKey: queryKeys.chat.feedback(conversationId ?? '__none__'),
    queryFn: async () => (await feedbackApi.getForConversation(conversationId!)).feedback_by_message,
    enabled: Boolean(conversationId),
  });

  const feedbackByMessage = React.useMemo(
    () => (conversationId ? feedbackQuery.data ?? {} : {}),
    [conversationId, feedbackQuery.data]
  );

  const feedbackMutation = useMutation({
    mutationFn: async (vars: {
      messageId: string;
      rating: FeedbackRating;
      reason?: string;
      expected_note?: string;
    }) =>
      feedbackApi.submit(vars.messageId, {
        rating: vars.rating,
        reason: vars.reason,
        expected_note: vars.expected_note,
      }),
    onSuccess: (_res, vars) => {
      if (conversationId) {
        void queryClient.invalidateQueries({ queryKey: queryKeys.chat.feedback(conversationId) });
      }
      toast.success(
        vars.rating === 'up' ? '感谢反馈：已标记为准确' : '感谢反馈：已提交 Badcase 待管理员处理'
      );
    },
    onError: (err) => {
      toast.error(err instanceof Error ? err.message : '提交反馈失败');
    },
  });

  const handleSubmitFeedback = React.useCallback(
    async (payload: {
      messageId: string;
      rating: FeedbackRating;
      reason?: string;
      expected_note?: string;
    }) => {
      await feedbackMutation.mutateAsync(payload);
    },
    [feedbackMutation]
  );

  const conversations = conversationsQuery.data ?? [];
  const rawMessages = React.useMemo(
    () => (conversationId ? messagesQuery.data ?? [] : []),
    [conversationId, messagesQuery.data]
  );

  // Enrich persisted messages with in-session route_layer / route_detail captured from ChatAskResponse
  const messages = React.useMemo<ChatMessage[]>(() => {
    if (!conversationId || rawMessages.length === 0) return rawMessages;
    return rawMessages.map((msg) => {
      if (msg.role !== 'assistant') return msg;
      const key = `${conversationId}:${msg.content}`;
      const liveMeta = liveMetaMap[key];
      if (!liveMeta) return msg;
      return {
        ...msg,
        route_layer: msg.route_layer ?? liveMeta.route_layer,
        route_detail: msg.route_detail ?? liveMeta.route_detail,
        router_source: msg.router_source ?? liveMeta.router_source,
        short_circuited: msg.short_circuited ?? liveMeta.short_circuited,
      };
    });
  }, [conversationId, rawMessages, liveMetaMap]);

  // Auto-scroll to latest message or streaming chunk
  React.useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [messages.length, pendingQuestion, streamingContent, streamingStage?.step, conversationId]);

  const createConvMutation = useMutation({
    mutationFn: async () =>
      (await chatApi.createConversation(activeDatasetId || undefined)).conversation,
    onSuccess: (conv) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.chat.conversations });
      setAskError(null);
      setMobileSidebarOpen(false);
      navigate(`/chat/${conv.id}`);
      window.requestAnimationFrame(() => textareaRef.current?.focus());
    },
    onError: (err) => {
      toast.error(err instanceof Error ? err.message : '创建对话失败');
    },
  });

  const handleRenameConversation = async (id: string, title: string) => {
    try {
      await chatApi.renameConversation(id, title);
      await queryClient.invalidateQueries({ queryKey: queryKeys.chat.conversations });
      toast.success('会话名称已更新');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '重命名失败');
      throw err;
    }
  };

  const handleDeleteConversation = async (id: string) => {
    try {
      await chatApi.deleteConversation(id);
      queryClient.removeQueries({ queryKey: queryKeys.chat.messages(id) });
      await queryClient.invalidateQueries({ queryKey: queryKeys.chat.conversations });
      toast.success('会话已删除');
      if (id === conversationId) {
        navigate('/chat', { replace: true });
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '删除会话失败');
      throw err;
    }
  };

  const commitCompletedAnswer = React.useCallback(
    (res: ChatAskResponse, question: string) => {
      const targetCid = res.conversation_id;

      // Preserve live route_layer / route_detail / router_source across refetches
      setLiveMetaMap((prev) => {
        const next = { ...prev };
        const entries = Object.keys(next);
        if (entries.length >= 40) {
          delete next[entries[0]];
        }
        next[`${targetCid}:${res.answer}`] = {
          route_layer: res.route_layer,
          route_detail: res.route_detail,
          router_source: res.router_source,
          short_circuited: res.short_circuited,
        };
        return next;
      });

      // Optimistically update messages cache so UI transitions without flicker
      queryClient.setQueryData<ChatMessage[]>(
        queryKeys.chat.messages(targetCid),
        (prev = []) => [
          ...prev,
          { role: 'user', content: question },
          {
            id: res.message_id ?? undefined,
            role: 'assistant',
            content: res.answer,
            sql_used: res.sql_used,
            tool_trace: res.tool_trace,
            route_layer: res.route_layer,
            route_detail: res.route_detail,
            router_source: res.router_source,
            short_circuited: res.short_circuited,
          },
        ]
      );

      if (!conversationId || conversationId !== targetCid) {
        navigate(`/chat/${targetCid}`, { replace: !conversationId });
      }

      void queryClient.invalidateQueries({ queryKey: queryKeys.chat.conversations });
      void queryClient.invalidateQueries({ queryKey: queryKeys.chat.messages(targetCid) });
    },
    [conversationId, navigate, queryClient]
  );

  const handleStopStream = () => {
    cancelActiveStream(true);
  };

  const handleSend = async () => {
    const trimmed = input.trim();
    if (!trimmed || isStreaming) return;

    const runId = streamRunIdRef.current + 1;
    streamRunIdRef.current = runId;
    const controller = new AbortController();
    abortControllerRef.current = controller;
    pendingQuestionRef.current = trimmed;

    setAskError(null);
    setPendingQuestion(trimmed);
    setStreamingContent('');
    setStreamingStage({ step: 'routing', label: '正在路由意图与选择工具…' });
    setIsStreaming(true);
    setInput('');

    const reqDatasetId = activeDatasetId || undefined;
    const reqConversationId = conversationId;

    try {
      const res = await chatApi.askStream(
        {
          question: trimmed,
          datasetId: reqDatasetId,
          conversationId: reqConversationId,
        },
        {
          onStage: (ev) => {
            if (streamRunIdRef.current !== runId) return;
            setStreamingStage(ev);
          },
          onDelta: (ev) => {
            if (streamRunIdRef.current !== runId) return;
            setStreamingContent((prev) => prev + ev.text);
          },
        },
        controller.signal
      );

      if (streamRunIdRef.current !== runId) return;
      abortControllerRef.current = null;
      pendingQuestionRef.current = null;
      setIsStreaming(false);
      setPendingQuestion(null);
      setStreamingContent('');
      setStreamingStage(null);
      commitCompletedAnswer(res, trimmed);
    } catch (err) {
      if (streamRunIdRef.current !== runId) return;
      if (controller.signal.aborted) {
        abortControllerRef.current = null;
        pendingQuestionRef.current = null;
        setIsStreaming(false);
        setPendingQuestion(null);
        setStreamingContent('');
        setStreamingStage(null);
        return;
      }

      // Automatic fallback to non-streaming /chat/ask when SSE channel is unavailable
      if (err instanceof StreamFallbackError) {
        try {
          setStreamingStage({ step: 'verifying', label: '流式通道不可用，已自动切换普通问数…' });
          const fallbackRes = await chatApi.ask(trimmed, reqDatasetId, reqConversationId);
          if (streamRunIdRef.current !== runId) return;
          abortControllerRef.current = null;
          pendingQuestionRef.current = null;
          setIsStreaming(false);
          setPendingQuestion(null);
          setStreamingContent('');
          setStreamingStage(null);
          commitCompletedAnswer(fallbackRes, trimmed);
          return;
        } catch (fallbackErr) {
          err = fallbackErr;
        }
      }

      abortControllerRef.current = null;
      pendingQuestionRef.current = null;
      setIsStreaming(false);
      setPendingQuestion(null);
      setStreamingContent('');
      setStreamingStage(null);
      // Keep user's input intact on failure so they can edit or retry
      setInput((prev) => prev || trimmed);
      setAskError(buildDegradationNotice(err));
      window.requestAnimationFrame(() => textareaRef.current?.focus());
    }
  };

  const handleSelectPrompt = (prompt: string) => {
    setInput(prompt);
    setAskError(null);
    window.requestAnimationFrame(() => {
      const el = textareaRef.current;
      if (el) {
        el.focus();
        const len = el.value.length;
        el.setSelectionRange(len, len);
      }
    });
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      handleSend();
    }
  };

  const activeConv = conversations.find((c) => c.id === conversationId);
  const showEmptyWorkspace =
    !conversationId || (!messagesQuery.isLoading && messages.length === 0 && !pendingQuestion);

  return (
    <div className="flex flex-col">
      <PageHeader
        title="智能问数"
        description="三层受控问数（L1 指标 / L2 语义 / L3 SQL）、RAG 检索与四步诊断工作流"
        badge={
          activeDataset ? (
            <Badge
              variant={
                activeDataset.schema_pack === 'olist'
                  ? 'purple'
                  : activeDataset.schema_pack === 'custom'
                    ? 'info'
                    : 'default'
              }
            >
              {activeDataset.name} ·{' '}
              {PACK_LABELS[activeDataset.schema_pack] || activeDataset.schema_pack}
            </Badge>
          ) : null
        }
        actions={
          <>
            <Button
              variant="outline"
              size="sm"
              className="lg:hidden"
              onClick={() => setMobileSidebarOpen(true)}
            >
              <History className="h-4 w-4" />
              会话列表
              {conversations.length > 0 && (
                <Badge variant="neutral" className="px-1.5 py-0 text-[10px] tabular-nums">
                  {conversations.length}
                </Badge>
              )}
            </Button>
            <Link
              to="/reports"
              className={buttonVariants({ variant: 'outline', size: 'sm' })}
            >
              <FileText className="h-4 w-4" />
              报告中心
            </Link>
          </>
        }
      />

      <div className="grid min-h-[540px] h-[calc(100vh-12rem)] grid-cols-1 gap-4 lg:grid-cols-[276px_minmax(0,1fr)]">
        {/* 左侧桌面会话边栏 */}
        <aside className="hidden overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] lg:flex lg:flex-col">
          <ConversationSidebar
            conversations={conversations}
            activeConversationId={conversationId}
            datasets={datasets}
            isLoading={conversationsQuery.isLoading}
            isCreating={createConvMutation.isPending}
            onCreate={() => {
              cancelActiveStream(false);
              createConvMutation.mutate();
            }}
            onSelect={(id) => {
              cancelActiveStream(false);
              setAskError(null);
              navigate(`/chat/${id}`);
            }}
            onRename={handleRenameConversation}
            onDelete={handleDeleteConversation}
          />
        </aside>

        {/* 主聊天区域 */}
        <section className="flex min-h-0 flex-col overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
          {/* 当前会话信息条 */}
          <div className="flex shrink-0 items-center justify-between gap-2 border-b border-[var(--border-subtle)] bg-[var(--bg-elevated)]/40 px-4 py-2.5">
            <div className="flex min-w-0 items-center gap-2">
              <MessageSquareText className="h-4 w-4 shrink-0 text-[var(--accent)]" />
              <span className="truncate text-sm font-medium text-[var(--text-primary)]">
                {activeConv ? activeConv.title : '新对话'}
              </span>
              {activeConv?.updated_at && (
                <span className="hidden text-xs text-[var(--text-muted)] tabular-nums sm:inline">
                  · 更新于 {activeConv.updated_at}
                </span>
              )}
            </div>
            {!showEmptyWorkspace && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setShowCompactSuggestions((v) => !v)}
                className="h-7 gap-1 px-2 text-xs"
              >
                <Sparkles className="h-3.5 w-3.5 text-[var(--accent)]" />
                {showCompactSuggestions ? '收起示例' : '示例问题'}
              </Button>
            )}
          </div>

          {/* 历史会话加载错误 */}
          {conversationsQuery.isError && (
            <div className="p-3 pb-0">
              <ErrorBanner
                title="会话列表加载失败"
                message={
                  conversationsQuery.error instanceof Error
                    ? conversationsQuery.error.message
                    : '无法获取会话列表'
                }
                onRetry={() => void conversationsQuery.refetch()}
              />
            </div>
          )}

          {/* 消息流区域 */}
          <div className="flex-1 overflow-y-auto px-4 py-4 space-y-4">
            {conversationId && messagesQuery.isLoading ? (
              <div className="space-y-4">
                <div className="flex justify-end">
                  <Skeleton className="h-12 w-56 rounded-2xl" />
                </div>
                <div className="flex justify-start">
                  <Skeleton className="h-36 w-full max-w-2xl rounded-2xl" />
                </div>
                <div className="flex justify-end">
                  <Skeleton className="h-12 w-64 rounded-2xl" />
                </div>
              </div>
            ) : conversationId && messagesQuery.isError ? (
              <ErrorBanner
                title="消息加载失败"
                message={
                  messagesQuery.error instanceof Error
                    ? messagesQuery.error.message
                    : '无法读取当前会话消息'
                }
                onRetry={() => void messagesQuery.refetch()}
              />
            ) : showEmptyWorkspace ? (
              <PromptSuggestions
                schemaPack={activeDataset?.schema_pack}
                onSelectPrompt={handleSelectPrompt}
              />
            ) : (
              <>
                {messages.map((msg, idx) => (
                  <MessageBubble
                    key={msg.id ?? `${msg.role}-${idx}`}
                    message={msg}
                    feedback={msg.id ? feedbackByMessage[msg.id] : undefined}
                    isSubmittingFeedback={
                      feedbackMutation.isPending &&
                      feedbackMutation.variables?.messageId === msg.id
                    }
                    onSubmitFeedback={msg.role === 'assistant' ? handleSubmitFeedback : undefined}
                  />
                ))}

                {pendingQuestion && (
                  <>
                    <MessageBubble
                      message={{ role: 'user', content: pendingQuestion }}
                    />
                    <StreamingMessageBubble
                      content={streamingContent}
                      stage={streamingStage}
                    />
                  </>
                )}
              </>
            )}
            <div ref={messagesEndRef} />
          </div>

          {/* 展开的快捷示例条（有对话记录时可选打开） */}
          {!showEmptyWorkspace && showCompactSuggestions && (
            <div className="shrink-0 border-t border-[var(--border-subtle)] bg-[var(--bg-elevated)]/30 px-4 py-2">
              <PromptSuggestions
                compact
                schemaPack={activeDataset?.schema_pack}
                onSelectPrompt={handleSelectPrompt}
              />
            </div>
          )}

          {/* 非阻断降级提示条 */}
          {askError && (
            <div
              role="alert"
              className="mx-4 mb-2 flex flex-col gap-2 rounded-xl border border-[var(--warning)]/40 bg-[var(--warning-soft)] px-3.5 py-2.5 text-[var(--warning)] sm:flex-row sm:items-center sm:justify-between"
            >
              <div className="flex items-start gap-2">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                <div className="space-y-0.5 text-xs">
                  <div className="font-semibold text-[var(--text-primary)]">
                    {askError.title}
                  </div>
                  <div className="text-[var(--text-secondary)]">{askError.message}</div>
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-1.5">
                {askError.isLlmOrNetwork && (
                  <Link
                    to="/overview"
                    className={cn(
                      buttonVariants({ variant: 'outline', size: 'sm' }),
                      'h-7 text-xs'
                    )}
                  >
                    前往经营总览
                  </Link>
                )}
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => void handleSend()}
                  disabled={!input.trim() || isStreaming}
                  className="h-7 text-xs"
                >
                  重试
                </Button>
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={() => setAskError(null)}
                  className="h-7 w-7"
                  aria-label="关闭提示"
                >
                  <X className="h-3.5 w-3.5" />
                </Button>
              </div>
            </div>
          )}

          {/* 输入框区域 */}
          <div className="shrink-0 border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3 sm:p-4">
            <div className="flex flex-col gap-2 rounded-xl border border-[var(--border-strong)] bg-[var(--bg-canvas)]/60 p-2 focus-within:border-[var(--accent)] focus-within:ring-2 focus-within:ring-[var(--accent)]/20">
              <Textarea
                ref={textareaRef}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={handleKeyDown}
                disabled={isStreaming}
                placeholder="输入业务分析问题，例如：统计各品类销售额 Top 5、诊断近期 GMV 变化原因…"
                rows={2}
                maxLength={4000}
                className="min-h-[56px] max-h-40 resize-y border-0 bg-transparent px-2 py-1 text-sm shadow-none focus-visible:ring-0"
              />
              <div className="flex items-center justify-between gap-2 px-1">
                <div className="flex items-center gap-2 text-[11px] text-[var(--text-muted)]">
                  <span className="inline-flex items-center gap-1">
                    <CornerDownLeft className="h-3 w-3" />
                    Enter 发送 · Shift+Enter 换行
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-[11px] text-[var(--text-muted)] tabular-nums">
                    {input.length}/4000
                  </span>
                  {isStreaming ? (
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={handleStopStream}
                      className="gap-1.5 border-[var(--danger)]/40 text-[var(--danger)] hover:bg-[var(--danger-soft)]"
                    >
                      <Square className="h-3 w-3 fill-current" />
                      停止生成
                    </Button>
                  ) : (
                    <Button
                      size="sm"
                      onClick={() => void handleSend()}
                      disabled={!input.trim()}
                      className="gap-1.5"
                    >
                      <Send className="h-3.5 w-3.5" />
                      发送
                    </Button>
                  )}
                </div>
              </div>
            </div>
          </div>
        </section>
      </div>

      {/* 移动端会话列表抽屉 */}
      <Dialog open={mobileSidebarOpen} onOpenChange={setMobileSidebarOpen}>
        <DialogContent side="right" className="p-0 max-w-xs">
          <DialogHeader className="border-b border-[var(--border-subtle)] px-4 py-3">
            <DialogTitle>历史会话</DialogTitle>
            <DialogDescription>切换、新建或管理当前工作空间的问答会话</DialogDescription>
          </DialogHeader>
          <div className="min-h-0 flex-1 overflow-hidden">
            <ConversationSidebar
              conversations={conversations}
              activeConversationId={conversationId}
              datasets={datasets}
              isLoading={conversationsQuery.isLoading}
              isCreating={createConvMutation.isPending}
              onCreate={() => {
                cancelActiveStream(false);
                createConvMutation.mutate();
              }}
              onSelect={(id) => {
                cancelActiveStream(false);
                setAskError(null);
                setMobileSidebarOpen(false);
                navigate(`/chat/${id}`);
              }}
              onRename={handleRenameConversation}
              onDelete={handleDeleteConversation}
            />
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}

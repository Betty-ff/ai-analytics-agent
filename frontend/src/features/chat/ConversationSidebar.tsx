import * as React from 'react';
import {
  Check,
  Database,
  Loader2,
  MessageSquare,
  Pencil,
  Plus,
  Trash2,
  X,
} from 'lucide-react';
import type { ConversationItem, DatasetItem } from '@/api/types';
import {
  Badge,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  Skeleton,
} from '@/components/ui';
import { cn } from '@/lib/cn';
import { formatDateTime } from '@/lib/format';

export interface ConversationSidebarProps {
  conversations: ConversationItem[];
  activeConversationId?: string;
  datasets: DatasetItem[];
  isLoading?: boolean;
  isCreating?: boolean;
  onCreate: () => void;
  onSelect: (conversationId: string) => void;
  onRename: (conversationId: string, title: string) => Promise<void>;
  onDelete: (conversationId: string) => Promise<void>;
  className?: string;
}

const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2})/;

const PACK_LABEL: Record<string, string> = {
  builtin: '内置',
  olist: 'Olist',
  custom: '自定义',
};

function formatConversationUpdatedAt(value?: string): string {
  if (!value) return '刚刚';
  const trimmed = value.trim();
  if (!trimmed) return '刚刚';
  if (ISO_DATE_RE.test(trimmed) && !Number.isNaN(Date.parse(trimmed))) {
    return formatDateTime(trimmed);
  }
  return trimmed;
}

export function ConversationSidebar({
  conversations,
  activeConversationId,
  datasets,
  isLoading = false,
  isCreating = false,
  onCreate,
  onSelect,
  onRename,
  onDelete,
  className,
}: ConversationSidebarProps) {
  const [editingId, setEditingId] = React.useState<string | null>(null);
  const [editingTitle, setEditingTitle] = React.useState('');
  const [isRenaming, setIsRenaming] = React.useState(false);

  const [deleteTarget, setDeleteTarget] = React.useState<ConversationItem | null>(null);
  const [isDeleting, setIsDeleting] = React.useState(false);

  const renameInputRef = React.useRef<HTMLInputElement>(null);

  const datasetMap = React.useMemo(() => {
    const map = new Map<string, DatasetItem>();
    for (const ds of datasets) {
      map.set(ds.id, ds);
    }
    return map;
  }, [datasets]);

  React.useEffect(() => {
    if (editingId) {
      renameInputRef.current?.focus();
      renameInputRef.current?.select();
    }
  }, [editingId]);

  const startEditing = (conv: ConversationItem) => {
    setEditingId(conv.id);
    setEditingTitle(conv.title || '新对话');
  };

  const cancelEditing = () => {
    setEditingId(null);
    setEditingTitle('');
  };

  const commitRename = async (conv: ConversationItem) => {
    const nextTitle = editingTitle.trim();
    if (!nextTitle || nextTitle === conv.title) {
      cancelEditing();
      return;
    }
    setIsRenaming(true);
    try {
      await onRename(conv.id, nextTitle);
      setEditingId(null);
      setEditingTitle('');
    } finally {
      setIsRenaming(false);
    }
  };

  const confirmDelete = async () => {
    if (!deleteTarget) return;
    setIsDeleting(true);
    try {
      await onDelete(deleteTarget.id);
      setDeleteTarget(null);
    } finally {
      setIsDeleting(false);
    }
  };

  return (
    <div className={cn('flex h-full flex-col', className)}>
      <div className="border-b border-[var(--border-subtle)] p-3">
        <Button
          onClick={onCreate}
          disabled={isCreating}
          className="w-full justify-center gap-2"
          size="sm"
        >
          {isCreating ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Plus className="h-4 w-4" />
          )}
          新建对话
        </Button>
      </div>

      <div className="flex-1 overflow-y-auto p-2 space-y-1">
        {isLoading ? (
          <div className="space-y-2 p-1">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-14 w-full rounded-lg" />
            ))}
          </div>
        ) : conversations.length === 0 ? (
          <div className="px-3 py-8 text-center">
            <MessageSquare className="mx-auto mb-2 h-6 w-6 text-[var(--text-muted)] opacity-60" />
            <p className="text-xs font-medium text-[var(--text-secondary)]">暂无历史会话</p>
            <p className="mt-1 text-[11px] text-[var(--text-muted)]">
              直接提问或点击上方按钮开启新对话
            </p>
          </div>
        ) : (
          conversations.map((conv) => {
            const isActive = conv.id === activeConversationId;
            const isEditing = conv.id === editingId;
            const ds = conv.dataset_id ? datasetMap.get(conv.dataset_id) : undefined;
            const timeLabel = formatConversationUpdatedAt(conv.updated_at ?? conv.created_at);

            return (
              <div
                key={conv.id}
                className={cn(
                  'group relative rounded-lg border px-2.5 py-2 transition-colors',
                  isActive
                    ? 'border-[var(--accent)]/40 bg-[var(--accent-soft)]'
                    : 'border-transparent hover:bg-[var(--bg-elevated)]'
                )}
              >
                {isEditing ? (
                  <div className="flex items-center gap-1">
                    <Input
                      ref={renameInputRef}
                      value={editingTitle}
                      onChange={(e) => setEditingTitle(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          void commitRename(conv);
                        } else if (e.key === 'Escape') {
                          e.preventDefault();
                          cancelEditing();
                        }
                      }}
                      disabled={isRenaming}
                      maxLength={200}
                      className="h-7 px-2 text-xs"
                      aria-label="重命名对话"
                    />
                    <Button
                      variant="ghost"
                      size="icon"
                      className="h-7 w-7 shrink-0 text-[var(--success)]"
                      onClick={() => void commitRename(conv)}
                      disabled={isRenaming}
                      aria-label="保存名称"
                    >
                      <Check className="h-3.5 w-3.5" />
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon"
                      className="h-7 w-7 shrink-0 text-[var(--text-muted)]"
                      onClick={cancelEditing}
                      disabled={isRenaming}
                      aria-label="取消重命名"
                    >
                      <X className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                ) : (
                  <div className="flex items-start justify-between gap-1.5">
                    <button
                      type="button"
                      onClick={() => onSelect(conv.id)}
                      className="min-w-0 flex-1 text-left cursor-pointer focus:outline-none"
                    >
                      <div
                        className={cn(
                          'truncate text-xs font-medium',
                          isActive
                            ? 'text-[var(--accent)]'
                            : 'text-[var(--text-primary)]'
                        )}
                        title={conv.title}
                      >
                        {conv.title || '新对话'}
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-1.5">
                        {ds && (
                          <Badge
                            variant={
                              ds.schema_pack === 'olist'
                                ? 'purple'
                                : ds.schema_pack === 'custom'
                                  ? 'info'
                                  : 'neutral'
                            }
                            className="max-w-[120px] truncate px-1.5 py-0 text-[10px]"
                            title={ds.name}
                          >
                            <Database className="h-2.5 w-2.5 shrink-0" />
                            <span className="truncate">
                              {ds.name || PACK_LABEL[ds.schema_pack] || ds.schema_pack}
                            </span>
                          </Badge>
                        )}
                        <span className="text-[10px] text-[var(--text-muted)] tabular-nums">
                          {timeLabel}
                        </span>
                      </div>
                    </button>

                    <div
                      className={cn(
                        'flex shrink-0 items-center gap-0.5 transition-opacity',
                        isActive ? 'opacity-100' : 'opacity-0 group-hover:opacity-100 focus-within:opacity-100'
                      )}
                    >
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-6 w-6 text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                        onClick={() => startEditing(conv)}
                        aria-label={`重命名 ${conv.title}`}
                        title="重命名"
                      >
                        <Pencil className="h-3 w-3" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-6 w-6 text-[var(--text-muted)] hover:text-[var(--danger)]"
                        onClick={() => setDeleteTarget(conv)}
                        aria-label={`删除 ${conv.title}`}
                        title="删除"
                      >
                        <Trash2 className="h-3 w-3" />
                      </Button>
                    </div>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>

      <Dialog
        open={Boolean(deleteTarget)}
        onOpenChange={(open) => {
          if (!open && !isDeleting) setDeleteTarget(null);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>确认删除对话</DialogTitle>
            <DialogDescription>
              将永久删除会话「{deleteTarget?.title || '新对话'}」及其全部历史消息，此操作不可撤销。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => setDeleteTarget(null)}
              disabled={isDeleting}
            >
              取消
            </Button>
            <Button
              variant="destructive"
              onClick={() => void confirmDelete()}
              disabled={isDeleting}
            >
              {isDeleting && <Loader2 className="h-4 w-4 animate-spin" />}
              确认删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

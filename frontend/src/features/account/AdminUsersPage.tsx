import * as React from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Eye,
  EyeOff,
  KeyRound,
  Power,
  RefreshCw,
  Search,
  ShieldCheck,
  Users,
} from 'lucide-react';
import { toast } from 'sonner';
import { ApiError, accountApi, queryKeys, type AdminUserItem } from '@/api';
import { useAuth } from '@/app/AuthContext';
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
} from '@/components/ui';
import { cn } from '@/lib/cn';
import { formatDateTime } from '@/lib/format';

function getErrorMessage(err: unknown, fallback = '操作失败'): string {
  if (err instanceof ApiError) return err.detail;
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}

function validateStrongPassword(pw: string): string | null {
  if (pw.length < 8) return '新密码长度至少为 8 位';
  if (!/[A-Za-z]/.test(pw) || !/\d/.test(pw)) {
    return '新密码需同时包含字母和数字';
  }
  return null;
}

export function AdminUsersPage() {
  const queryClient = useQueryClient();
  const { user: currentUser } = useAuth();

  const [search, setSearch] = React.useState('');
  const [toggleTarget, setToggleTarget] = React.useState<AdminUserItem | null>(null);
  const [resetTarget, setResetTarget] = React.useState<AdminUserItem | null>(null);
  const [newPassword, setNewPassword] = React.useState('');
  const [confirmPassword, setConfirmPassword] = React.useState('');
  const [showPassword, setShowPassword] = React.useState(false);
  const [resetError, setResetError] = React.useState('');

  const usersQuery = useQuery({
    queryKey: queryKeys.account.adminUsers,
    queryFn: async () => (await accountApi.adminListUsers()).users,
  });

  const setActiveMutation = useMutation({
    mutationFn: ({ targetUserId, isActive }: { targetUserId: string; isActive: boolean }) =>
      accountApi.adminSetActive(targetUserId, isActive),
    onSuccess: async (_res, vars) => {
      setToggleTarget(null);
      await queryClient.invalidateQueries({ queryKey: queryKeys.account.adminUsers });
      toast.success(vars.isActive ? '已启用该账号' : '已停用该账号并吊销其会话');
    },
    onError: (err) => {
      toast.error(getErrorMessage(err, '更新账号状态失败'));
    },
  });

  const resetPasswordMutation = useMutation({
    mutationFn: ({ targetUserId, pw }: { targetUserId: string; pw: string }) =>
      accountApi.adminResetPassword(targetUserId, pw),
    onSuccess: () => {
      setResetTarget(null);
      setNewPassword('');
      setConfirmPassword('');
      setResetError('');
      toast.success('已重置用户密码并使其旧会话失效');
    },
    onError: (err) => {
      const msg = getErrorMessage(err, '重置密码失败');
      setResetError(msg);
      toast.error(msg);
    },
  });

  const users = usersQuery.data ?? [];

  const filteredUsers = React.useMemo(() => {
    const kw = search.trim().toLowerCase();
    if (!kw) return users;
    return users.filter((u) => {
      return (
        u.username.toLowerCase().includes(kw) ||
        (u.display_name || '').toLowerCase().includes(kw) ||
        (u.email || '').toLowerCase().includes(kw) ||
        u.role.toLowerCase().includes(kw)
      );
    });
  }, [users, search]);

  const openResetDialog = (target: AdminUserItem) => {
    setResetTarget(target);
    setNewPassword('');
    setConfirmPassword('');
    setShowPassword(false);
    setResetError('');
  };

  const handleConfirmReset = (e: React.FormEvent) => {
    e.preventDefault();
    if (!resetTarget) return;
    setResetError('');

    const strengthErr = validateStrongPassword(newPassword);
    if (strengthErr) {
      setResetError(strengthErr);
      return;
    }
    if (newPassword !== confirmPassword) {
      setResetError('两次输入的密码不一致');
      return;
    }

    resetPasswordMutation.mutate({ targetUserId: resetTarget.user_id, pw: newPassword });
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="用户管理"
        description="平台管理员专用：搜索租户账号、启停用户状态与重置密码"
        badge={
          <Badge variant="neutral" className="tabular-nums">
            <Users className="h-3 w-3" />共 {users.length} 位用户
          </Badge>
        }
        actions={
          <>
            <div className="relative w-full sm:w-64">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[var(--text-muted)]" />
              <Input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="搜索用户名、姓名或邮箱..."
                aria-label="搜索用户"
                className="pl-9"
              />
            </div>
            <Button
              variant="outline"
              size="sm"
              onClick={() => void usersQuery.refetch()}
              disabled={usersQuery.isFetching}
            >
              <RefreshCw className={cn('h-3.5 w-3.5', usersQuery.isFetching && 'animate-spin')} />
              刷新
            </Button>
          </>
        }
      />

      {usersQuery.isLoading ? (
        <PageSkeleton cards={0} rows={5} />
      ) : usersQuery.isError ? (
        <ErrorBanner
          title="加载用户列表失败"
          message={getErrorMessage(usersQuery.error, '无法获取管理员用户列表')}
          onRetry={() => void usersQuery.refetch()}
        />
      ) : filteredUsers.length === 0 ? (
        <EmptyState
          icon={<ShieldCheck className="h-5 w-5" />}
          title={search.trim() ? '未找到匹配用户' : '暂无用户记录'}
          description={
            search.trim()
              ? `没有与“${search.trim()}”匹配的用户名、显示名或邮箱。`
              : '当前系统尚未创建其他账号。'
          }
          action={
            search.trim() ? (
              <Button variant="outline" size="sm" onClick={() => setSearch('')}>
                清除搜索条件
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
                  <TableHead>用户名</TableHead>
                  <TableHead>显示名称</TableHead>
                  <TableHead>电子邮箱</TableHead>
                  <TableHead>角色</TableHead>
                  <TableHead>状态</TableHead>
                  <TableHead>最近登录</TableHead>
                  <TableHead className="text-right">操作</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {filteredUsers.map((row) => {
                  const isSelf = Boolean(currentUser?.user_id && row.user_id === currentUser.user_id);
                  const preventSelfDeactivate = isSelf && row.is_active;
                  return (
                    <TableRow key={row.user_id}>
                      <TableCell className="font-medium text-[var(--text-primary)]">
                        <div className="flex items-center gap-2">
                          <span>@{row.username}</span>
                          {isSelf && (
                            <Badge variant="info" className="text-[11px]">
                              当前账号
                            </Badge>
                          )}
                        </div>
                      </TableCell>
                      <TableCell className="text-[var(--text-secondary)]">
                        {row.display_name || row.username}
                      </TableCell>
                      <TableCell className="text-xs text-[var(--text-muted)]">
                        {row.email || '—'}
                      </TableCell>
                      <TableCell>
                        <Badge variant={row.role === 'admin' ? 'default' : 'neutral'}>
                          {row.role === 'admin' ? '管理员' : '成员'}
                        </Badge>
                      </TableCell>
                      <TableCell>
                        <Badge variant={row.is_active ? 'success' : 'danger'}>
                          {row.is_active ? '已启用' : '已停用'}
                        </Badge>
                      </TableCell>
                      <TableCell className="whitespace-nowrap text-xs text-[var(--text-muted)] tabular-nums">
                        {formatDateTime(row.last_login_at)}
                      </TableCell>
                      <TableCell className="text-right">
                        <div className="inline-flex items-center justify-end gap-1.5">
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={preventSelfDeactivate}
                            title={
                              preventSelfDeactivate
                                ? '不能停用当前登录的管理员账号'
                                : row.is_active
                                  ? '停用该用户'
                                  : '启用该用户'
                            }
                            onClick={() => setToggleTarget(row)}
                          >
                            <Power className="h-3.5 w-3.5" />
                            {row.is_active ? '停用' : '启用'}
                          </Button>
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => openResetDialog(row)}
                          >
                            <KeyRound className="h-3.5 w-3.5" />
                            重置密码
                          </Button>
                        </div>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}

      {/* Active / Deactivate Confirmation Dialog */}
      <Dialog
        open={Boolean(toggleTarget)}
        onOpenChange={(open) => {
          if (!open) setToggleTarget(null);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              {toggleTarget?.is_active ? '确认停用账号？' : '确认启用账号？'}
            </DialogTitle>
            <DialogDescription>
              {toggleTarget?.is_active
                ? `停用后，用户 @${toggleTarget.username}（${toggleTarget.display_name || toggleTarget.username}）的现有会话将立即失效且无法继续登录。`
                : `启用后，用户 @${toggleTarget?.username} 将恢复正常登录与访问权限。`}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => setToggleTarget(null)}
              disabled={setActiveMutation.isPending}
            >
              取消
            </Button>
            <Button
              variant={toggleTarget?.is_active ? 'destructive' : 'default'}
              disabled={!toggleTarget || setActiveMutation.isPending}
              onClick={() => {
                if (!toggleTarget) return;
                if (toggleTarget.user_id === currentUser?.user_id && toggleTarget.is_active) {
                  toast.error('不能停用当前登录的管理员账号');
                  return;
                }
                setActiveMutation.mutate({
                  targetUserId: toggleTarget.user_id,
                  isActive: !toggleTarget.is_active,
                });
              }}
            >
              {setActiveMutation.isPending
                ? '提交中...'
                : toggleTarget?.is_active
                  ? '确认停用'
                  : '确认启用'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Reset Password Dialog */}
      <Dialog
        open={Boolean(resetTarget)}
        onOpenChange={(open) => {
          if (!open) {
            setResetTarget(null);
            setResetError('');
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>重置用户密码</DialogTitle>
            <DialogDescription>
              为用户 @{resetTarget?.username} 设置新密码（至少 8 位且同时包含字母和数字）。重置后该用户所有现有登录会话将失效。
            </DialogDescription>
          </DialogHeader>

          <form onSubmit={handleConfirmReset} className="mt-2 space-y-4">
            <div className="space-y-1.5">
              <label
                htmlFor="admin-reset-new-pw"
                className="text-xs font-medium text-[var(--text-secondary)]"
              >
                新密码
              </label>
              <div className="relative">
                <Input
                  id="admin-reset-new-pw"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="new-password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="至少 8 位，包含字母和数字"
                  className="pr-9"
                  disabled={resetPasswordMutation.isPending}
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  className="absolute right-2.5 top-2 text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer"
                  aria-label={showPassword ? '隐藏密码' : '显示密码'}
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="admin-reset-confirm-pw"
                className="text-xs font-medium text-[var(--text-secondary)]"
              >
                确认新密码
              </label>
              <Input
                id="admin-reset-confirm-pw"
                type={showPassword ? 'text' : 'password'}
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                placeholder="请再次输入新密码"
                disabled={resetPasswordMutation.isPending}
              />
            </div>

            {resetError && (
              <div
                role="alert"
                className="rounded-lg border border-[var(--danger)]/30 bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)]"
              >
                {resetError}
              </div>
            )}

            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => setResetTarget(null)}
                disabled={resetPasswordMutation.isPending}
              >
                取消
              </Button>
              <Button type="submit" disabled={resetPasswordMutation.isPending}>
                {resetPasswordMutation.isPending ? '重置中...' : '确认重置'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}

import * as React from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Activity,
  AlertTriangle,
  Database,
  Eye,
  EyeOff,
  FileText,
  HardDrive,
  KeyRound,
  LogOut,
  MessageSquare,
  RefreshCw,
  Save,
  Shield,
  User,
} from 'lucide-react';
import { toast } from 'sonner';
import { ApiError, accountApi, queryKeys } from '@/api';
import { useAuth } from '@/app/AuthContext';
import { ErrorBanner, EmptyState, PageHeader, PageSkeleton } from '@/components/feedback';
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from '@/components/ui';
import { formatDateTime, formatFileSizeMb, formatNumber } from '@/lib/format';
import { cn } from '@/lib/cn';

type SettingsTab = 'profile' | 'security' | 'usage' | 'audit';

const VALID_TABS: SettingsTab[] = ['profile', 'security', 'usage', 'audit'];

function normalizeTab(raw?: string): SettingsTab {
  return VALID_TABS.includes(raw as SettingsTab) ? (raw as SettingsTab) : 'profile';
}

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

const AUDIT_ACTION_META: Record<string, { label: string; variant: 'default' | 'neutral' | 'success' | 'warning' | 'danger' | 'info' }> = {
  'auth.login': { label: '账号登录', variant: 'info' },
  'auth.register': { label: '账号注册', variant: 'success' },
  'auth.password_changed': { label: '修改密码', variant: 'warning' },
  'auth.revoke_all': { label: '强退全部设备', variant: 'danger' },
  'user.profile_updated': { label: '更新资料', variant: 'default' },
  'admin.set_active': { label: '启停用户', variant: 'warning' },
  'admin.reset_password': { label: '管理员重置密码', variant: 'warning' },
  'dataset.failed': { label: '数据集处理失败', variant: 'danger' },
  'report.failed': { label: '报告生成失败', variant: 'danger' },
};

const DETAIL_KEY_LABELS: Record<string, string> = {
  username: '用户名',
  role: '角色',
  display_name: '显示名',
  email: '邮箱',
  token_version: '令牌版本',
  target_user_id: '目标用户',
  is_active: '状态',
  dataset_id: '数据集',
  report_id: '报告',
  reason: '原因',
};

function formatAuditDetail(rawDetail: string): string {
  const trimmed = (rawDetail || '').trim();
  if (!trimmed) return '—';
  try {
    const parsed: unknown = JSON.parse(trimmed);
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
      const entries = Object.entries(parsed as Record<string, unknown>);
      if (entries.length === 0) return '—';
      return entries
        .map(([key, val]) => {
          const label = DETAIL_KEY_LABELS[key] ?? key;
          if (key === 'is_active') {
            return `${label}: ${val ? '启用' : '停用'}`;
          }
          if (val === null || val === undefined || val === '') {
            return `${label}: —`;
          }
          if (typeof val === 'object') {
            return `${label}: ${JSON.stringify(val)}`;
          }
          return `${label}: ${String(val)}`;
        })
        .join(' · ');
    }
    return String(parsed);
  } catch {
    return trimmed;
  }
}

export function SettingsPage() {
  const navigate = useNavigate();
  const { tab: rawTab } = useParams();
  const activeTab = normalizeTab(rawTab);

  const handleTabChange = (next: string) => {
    const target = normalizeTab(next);
    navigate(`/settings/${target}`);
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="账户设置"
        description="管理个人资料、修改密码、强制下线设备、查看空间配额与审计日志"
        badge={<Badge variant="neutral">个人中心</Badge>}
      />

      <Tabs value={activeTab} onValueChange={handleTabChange}>
        <TabsList className="grid w-full grid-cols-2 sm:inline-flex sm:w-auto">
          <TabsTrigger value="profile" className="gap-1.5">
            <User className="h-3.5 w-3.5" />
            个人资料
          </TabsTrigger>
          <TabsTrigger value="security" className="gap-1.5">
            <Shield className="h-3.5 w-3.5" />
            账户安全
          </TabsTrigger>
          <TabsTrigger value="usage" className="gap-1.5">
            <HardDrive className="h-3.5 w-3.5" />
            空间配额
          </TabsTrigger>
          <TabsTrigger value="audit" className="gap-1.5">
            <Activity className="h-3.5 w-3.5" />
            审计日志
          </TabsTrigger>
        </TabsList>

        <TabsContent value="profile">
          <ProfileTab />
        </TabsContent>
        <TabsContent value="security">
          <SecurityTab />
        </TabsContent>
        <TabsContent value="usage">
          <UsageTab />
        </TabsContent>
        <TabsContent value="audit">
          <AuditTab />
        </TabsContent>
      </Tabs>
    </div>
  );
}

// ── Tab 1: Profile ───────────────────────────────────────────

function ProfileTab() {
  const queryClient = useQueryClient();
  const { workspaceId, refreshMe } = useAuth();

  const profileQuery = useQuery({
    queryKey: queryKeys.account.profile,
    queryFn: async () => (await accountApi.getProfile()).profile,
  });

  const [displayName, setDisplayName] = React.useState('');
  const [email, setEmail] = React.useState('');
  const [formError, setFormError] = React.useState('');

  React.useEffect(() => {
    if (profileQuery.data) {
      setDisplayName(profileQuery.data.display_name || '');
      setEmail(profileQuery.data.email || '');
    }
  }, [profileQuery.data]);

  const updateMutation = useMutation({
    mutationFn: (payload: { display_name: string; email: string }) =>
      accountApi.updateProfile(payload),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.account.profile });
      await refreshMe();
      toast.success('个人资料已更新');
    },
    onError: (err) => {
      const msg = getErrorMessage(err, '保存失败');
      setFormError(msg);
      toast.error(msg);
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setFormError('');
    const cleanName = displayName.trim();
    const cleanEmail = email.trim();

    if (!cleanName) {
      setFormError('显示名称不能为空');
      return;
    }
    if (cleanName.length > 64) {
      setFormError('显示名称长度不能超过 64 个字符');
      return;
    }
    if (cleanEmail && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(cleanEmail)) {
      setFormError('请输入有效的电子邮箱地址');
      return;
    }
    updateMutation.mutate({ display_name: cleanName, email: cleanEmail });
  };

  if (profileQuery.isLoading) {
    return <PageSkeleton cards={0} rows={4} />;
  }

  if (profileQuery.isError || !profileQuery.data) {
    return (
      <ErrorBanner
        title="加载个人资料失败"
        message={getErrorMessage(profileQuery.error, '无法获取账户信息')}
        onRetry={() => void profileQuery.refetch()}
      />
    );
  }

  const profile = profileQuery.data;

  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <Card className="lg:col-span-2">
        <CardHeader>
          <CardTitle>基本信息</CardTitle>
          <CardDescription>修改展示名称与联系邮箱，保存后同步至顶部导航栏</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="space-y-1.5">
              <label
                htmlFor="profile-display-name"
                className="text-xs font-medium text-[var(--text-secondary)]"
              >
                显示名称
              </label>
              <Input
                id="profile-display-name"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="请输入显示名称"
                maxLength={64}
                disabled={updateMutation.isPending}
              />
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="profile-email"
                className="text-xs font-medium text-[var(--text-secondary)]"
              >
                电子邮箱
              </label>
              <Input
                id="profile-email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@example.com（选填）"
                maxLength={128}
                disabled={updateMutation.isPending}
              />
            </div>

            {formError && (
              <div
                role="alert"
                className="rounded-lg border border-[var(--danger)]/30 bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)]"
              >
                {formError}
              </div>
            )}

            <div className="flex items-center justify-end gap-2 pt-2">
              <Button
                type="button"
                variant="outline"
                disabled={updateMutation.isPending}
                onClick={() => {
                  setDisplayName(profile.display_name || '');
                  setEmail(profile.email || '');
                  setFormError('');
                }}
              >
                重置
              </Button>
              <Button type="submit" disabled={updateMutation.isPending}>
                <Save className="h-4 w-4" />
                {updateMutation.isPending ? '保存中...' : '保存修改'}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>账号档案</CardTitle>
          <CardDescription>租户归属与登录审计元数据（只读）</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3.5 text-sm">
          <div className="flex items-center justify-between gap-3 border-b border-[var(--border-subtle)] pb-2.5">
            <span className="text-xs text-[var(--text-muted)]">登录用户名</span>
            <span className="font-medium text-[var(--text-primary)]">@{profile.username}</span>
          </div>
          <div className="flex items-center justify-between gap-3 border-b border-[var(--border-subtle)] pb-2.5">
            <span className="text-xs text-[var(--text-muted)]">账号角色</span>
            <Badge variant={profile.role === 'admin' ? 'default' : 'neutral'}>
              {profile.role === 'admin' ? '管理员 (admin)' : '普通成员 (member)'}
            </Badge>
          </div>
          <div className="flex items-center justify-between gap-3 border-b border-[var(--border-subtle)] pb-2.5">
            <span className="text-xs text-[var(--text-muted)]">工作空间 ID</span>
            <span
              className="max-w-[180px] truncate font-mono text-xs text-[var(--text-secondary)] tabular-nums"
              title={workspaceId || '—'}
            >
              {workspaceId || '—'}
            </span>
          </div>
          <div className="flex items-center justify-between gap-3 border-b border-[var(--border-subtle)] pb-2.5">
            <span className="text-xs text-[var(--text-muted)]">创建时间</span>
            <span className="text-xs text-[var(--text-secondary)] tabular-nums">
              {formatDateTime(profile.created_at)}
            </span>
          </div>
          <div className="flex items-center justify-between gap-3">
            <span className="text-xs text-[var(--text-muted)]">最近登录</span>
            <span className="text-xs text-[var(--text-secondary)] tabular-nums">
              {formatDateTime(profile.last_login_at)}
            </span>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

// ── Tab 2: Security ──────────────────────────────────────────

function SecurityTab() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { setToken, logout } = useAuth();

  const [oldPassword, setOldPassword] = React.useState('');
  const [newPassword, setNewPassword] = React.useState('');
  const [confirmPassword, setConfirmPassword] = React.useState('');
  const [showPasswords, setShowPasswords] = React.useState(false);
  const [pwError, setPwError] = React.useState('');

  const [revokeDialogOpen, setRevokeDialogOpen] = React.useState(false);

  const changePasswordMutation = useMutation({
    mutationFn: ({ oldPw, newPw }: { oldPw: string; newPw: string }) =>
      accountApi.changePassword(oldPw, newPw),
    onSuccess: (res) => {
      // 立即刷新本地 Token，防止 token_version 递增导致当前会话掉线
      setToken(res.token);
      setOldPassword('');
      setNewPassword('');
      setConfirmPassword('');
      setPwError('');
      void queryClient.invalidateQueries({ queryKey: ['account', 'audit'] });
      toast.success('密码修改成功，当前会话令牌已自动刷新');
    },
    onError: (err) => {
      const msg = getErrorMessage(err, '密码修改失败');
      setPwError(msg);
      toast.error(msg);
    },
  });

  const revokeMutation = useMutation({
    mutationFn: () => accountApi.revokeSessions(),
    onSuccess: async () => {
      setRevokeDialogOpen(false);
      toast.success('已强退所有设备，请重新登录');
      await logout({ skipApi: true, silent: true });
      navigate('/login', { replace: true });
    },
    onError: (err) => {
      toast.error(getErrorMessage(err, '吊销会话失败'));
    },
  });

  const handlePasswordSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setPwError('');

    if (!oldPassword) {
      setPwError('请输入当前原密码');
      return;
    }
    const strengthErr = validateStrongPassword(newPassword);
    if (strengthErr) {
      setPwError(strengthErr);
      return;
    }
    if (newPassword !== confirmPassword) {
      setPwError('两次输入的新密码不一致');
      return;
    }

    changePasswordMutation.mutate({ oldPw: oldPassword, newPw: newPassword });
  };

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between gap-2">
            <div>
              <CardTitle>修改登录密码</CardTitle>
              <CardDescription className="mt-1">
                新密码至少 8 位且需同时包含字母和数字；修改后自动签发新令牌，当前浏览器不会掉线
              </CardDescription>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              onClick={() => setShowPasswords((prev) => !prev)}
              aria-label={showPasswords ? '隐藏密码' : '显示密码'}
              title={showPasswords ? '隐藏密码' : '显示密码'}
            >
              {showPasswords ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
            </Button>
          </div>
        </CardHeader>
        <CardContent>
          <form onSubmit={handlePasswordSubmit} className="space-y-4">
            <div className="space-y-1.5">
              <label
                htmlFor="sec-old-password"
                className="text-xs font-medium text-[var(--text-secondary)]"
              >
                当前密码
              </label>
              <Input
                id="sec-old-password"
                type={showPasswords ? 'text' : 'password'}
                autoComplete="current-password"
                value={oldPassword}
                onChange={(e) => setOldPassword(e.target.value)}
                placeholder="请输入原密码"
                disabled={changePasswordMutation.isPending}
              />
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="sec-new-password"
                className="text-xs font-medium text-[var(--text-secondary)]"
              >
                新密码
              </label>
              <Input
                id="sec-new-password"
                type={showPasswords ? 'text' : 'password'}
                autoComplete="new-password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder="至少 8 位，包含字母和数字"
                disabled={changePasswordMutation.isPending}
              />
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="sec-confirm-password"
                className="text-xs font-medium text-[var(--text-secondary)]"
              >
                确认新密码
              </label>
              <Input
                id="sec-confirm-password"
                type={showPasswords ? 'text' : 'password'}
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                placeholder="请再次输入新密码"
                disabled={changePasswordMutation.isPending}
              />
            </div>

            {pwError && (
              <div
                role="alert"
                className="rounded-lg border border-[var(--danger)]/30 bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)]"
              >
                {pwError}
              </div>
            )}

            <div className="flex justify-end pt-1">
              <Button type="submit" disabled={changePasswordMutation.isPending}>
                <KeyRound className="h-4 w-4" />
                {changePasswordMutation.isPending ? '提交中...' : '更新密码'}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      <Card className="border-[var(--danger)]/30">
        <CardHeader>
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 text-[var(--danger)]" />
            <CardTitle className="text-[var(--danger)]">危险操作区</CardTitle>
          </div>
          <CardDescription>
            立即递增令牌版本号并吊销所有已登录设备（含当前设备）的会话凭据
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="rounded-lg border border-[var(--danger)]/20 bg-[var(--danger-soft)] p-4 text-xs leading-relaxed text-[var(--text-secondary)]">
            当您怀疑账号在公共终端遗留登录态或令牌可能泄露时，可执行强制下线。操作成功后，所有设备均需使用用户名与密码重新登录。
          </div>

          <Button
            variant="destructive"
            onClick={() => setRevokeDialogOpen(true)}
            disabled={revokeMutation.isPending}
          >
            <LogOut className="h-4 w-4" />
            强制下线所有设备
          </Button>
        </CardContent>
      </Card>

      <Dialog open={revokeDialogOpen} onOpenChange={setRevokeDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>确认强制下线所有设备？</DialogTitle>
            <DialogDescription>
              此操作将使当前账号在全部终端上的会话令牌立即失效，您也将立即退出登录并跳转至登录页。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => setRevokeDialogOpen(false)}
              disabled={revokeMutation.isPending}
            >
              取消
            </Button>
            <Button
              variant="destructive"
              onClick={() => revokeMutation.mutate()}
              disabled={revokeMutation.isPending}
            >
              {revokeMutation.isPending ? '执行中...' : '确认强制下线'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

// ── Tab 3: Usage ─────────────────────────────────────────────

function UsageTab() {
  const usageQuery = useQuery({
    queryKey: queryKeys.account.usage,
    queryFn: async () => (await accountApi.getUsage()).usage,
  });

  if (usageQuery.isLoading) {
    return <PageSkeleton cards={4} rows={2} />;
  }

  if (usageQuery.isError || !usageQuery.data) {
    return (
      <ErrorBanner
        title="加载空间配额失败"
        message={getErrorMessage(usageQuery.error, '无法获取工作空间用量')}
        onRetry={() => void usageQuery.refetch()}
      />
    );
  }

  const usage = usageQuery.data;
  const convLimit = usage.conversation_limit > 0 ? usage.conversation_limit : 50;
  const convRatio = Math.min(1, usage.conversation_count / convLimit);
  const convPct = Math.round(convRatio * 100);
  const convBarColor =
    convPct >= 95
      ? 'bg-[var(--danger)]'
      : convPct >= 80
        ? 'bg-[var(--warning)]'
        : 'bg-[var(--accent)]';

  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="text-xs font-medium text-[var(--text-muted)]">
              就绪数据集
            </CardTitle>
            <Database className="h-4 w-4 text-[var(--accent)]" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold tabular-nums text-[var(--text-primary)]">
              {formatNumber(usage.dataset_count)}
            </div>
            <p className="mt-1 text-xs text-[var(--text-muted)]">当前工作空间可用数据源</p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="text-xs font-medium text-[var(--text-muted)]">
              活跃会话配额
            </CardTitle>
            <MessageSquare className="h-4 w-4 text-[var(--info)]" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold tabular-nums text-[var(--text-primary)]">
              {formatNumber(usage.conversation_count)}{' '}
              <span className="text-sm font-normal text-[var(--text-muted)]">
                / {formatNumber(convLimit)}
              </span>
            </div>
            <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-[var(--bg-elevated)]">
              <div
                className={cn('h-full rounded-full transition-all', convBarColor)}
                style={{ width: `${convPct}%` }}
              />
            </div>
            <p className="mt-1.5 text-xs text-[var(--text-muted)] tabular-nums">
              已占用 {convPct}% 上限
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="text-xs font-medium text-[var(--text-muted)]">
              已生成分析报告
            </CardTitle>
            <FileText className="h-4 w-4 text-[var(--success)]" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold tabular-nums text-[var(--text-primary)]">
              {formatNumber(usage.report_count)}
            </div>
            <p className="mt-1 text-xs text-[var(--text-muted)]">支持 PDF / Markdown / HTML</p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="text-xs font-medium text-[var(--text-muted)]">
              工作空间存储占用
            </CardTitle>
            <HardDrive className="h-4 w-4 text-[var(--warning)]" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold tabular-nums text-[var(--text-primary)]">
              {formatFileSizeMb(usage.storage_mb)}
            </div>
            <p className="mt-1 text-xs text-[var(--text-muted)] tabular-nums">
              原始统计：{usage.storage_mb.toFixed(2)} MB
            </p>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-2">
          <div>
            <CardTitle>配额使用明细</CardTitle>
            <CardDescription className="mt-1">
              空间数据按租户目录隔离统计；接近上限时可清理旧对话或历史报告
            </CardDescription>
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void usageQuery.refetch()}
            disabled={usageQuery.isFetching}
          >
            <RefreshCw className={cn('h-3.5 w-3.5', usageQuery.isFetching && 'animate-spin')} />
            刷新用量
          </Button>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="space-y-2">
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium text-[var(--text-secondary)]">AI 问数会话数</span>
              <span className="text-[var(--text-muted)] tabular-nums">
                {formatNumber(usage.conversation_count)} / {formatNumber(convLimit)}（{convPct}%）
              </span>
            </div>
            <div className="h-2.5 w-full overflow-hidden rounded-full bg-[var(--bg-elevated)]">
              <div
                className={cn('h-full rounded-full transition-all', convBarColor)}
                style={{ width: `${convPct}%` }}
              />
            </div>
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium text-[var(--text-secondary)]">数据与报告制品目录</span>
              <span className="text-[var(--text-muted)] tabular-nums">
                {formatFileSizeMb(usage.storage_mb)}（{formatNumber(usage.dataset_count)} 个数据集 ·{' '}
                {formatNumber(usage.report_count)} 份报告）
              </span>
            </div>
            <div className="h-2.5 w-full overflow-hidden rounded-full bg-[var(--bg-elevated)]">
              <div
                className="h-full rounded-full bg-[var(--success)] transition-all"
                style={{
                  width: `${usage.storage_mb > 0 ? Math.max(4, Math.min(100, Math.round(usage.storage_mb))) : 0}%`,
                }}
              />
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

// ── Tab 4: Audit Logs ────────────────────────────────────────

function AuditTab() {
  const [limit, setLimit] = React.useState<'25' | '50' | '100'>('25');
  const numericLimit = Number(limit);

  const auditQuery = useQuery({
    queryKey: queryKeys.account.auditLogs(numericLimit),
    queryFn: async () => (await accountApi.listAuditLogs(numericLimit)).logs,
  });

  return (
    <Card>
      <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <CardTitle>个人操作审计日志</CardTitle>
          <CardDescription className="mt-1">
            记录登录、资料修改、密码变更及系统任务等关键安全事件
          </CardDescription>
        </div>

        <div className="flex items-center gap-2">
          <span className="text-xs text-[var(--text-muted)]">显示条数</span>
          <Select value={limit} onValueChange={(v) => setLimit(v as '25' | '50' | '100')}>
            <SelectTrigger className="h-8 w-[104px]" aria-label="选择审计日志展示条数">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="25">最近 25 条</SelectItem>
              <SelectItem value="50">最近 50 条</SelectItem>
              <SelectItem value="100">最近 100 条</SelectItem>
            </SelectContent>
          </Select>

          <Button
            variant="outline"
            size="sm"
            onClick={() => void auditQuery.refetch()}
            disabled={auditQuery.isFetching}
          >
            <RefreshCw className={cn('h-3.5 w-3.5', auditQuery.isFetching && 'animate-spin')} />
            刷新
          </Button>
        </div>
      </CardHeader>

      <CardContent>
        {auditQuery.isLoading ? (
          <PageSkeleton cards={0} rows={5} />
        ) : auditQuery.isError ? (
          <ErrorBanner
            title="加载审计日志失败"
            message={getErrorMessage(auditQuery.error, '无法读取审计日志')}
            onRetry={() => void auditQuery.refetch()}
          />
        ) : !auditQuery.data || auditQuery.data.length === 0 ? (
          <EmptyState
            icon={<Activity className="h-5 w-5" />}
            title="暂无审计记录"
            description="当前工作空间尚未记录相关安全审计事件。"
          />
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-[180px]">时间</TableHead>
                <TableHead className="w-[220px]">操作事件</TableHead>
                <TableHead>摘要详情</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {auditQuery.data.map((entry, idx) => {
                const meta = AUDIT_ACTION_META[entry.action];
                return (
                  <TableRow key={`${entry.time}-${entry.action}-${idx}`}>
                    <TableCell className="whitespace-nowrap text-xs text-[var(--text-muted)] tabular-nums">
                      {entry.time || '—'}
                    </TableCell>
                    <TableCell>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge variant={meta?.variant ?? 'neutral'}>
                          {meta?.label ?? entry.action}
                        </Badge>
                        {meta && (
                          <span className="font-mono text-[11px] text-[var(--text-muted)]">
                            {entry.action}
                          </span>
                        )}
                      </div>
                    </TableCell>
                    <TableCell className="text-xs text-[var(--text-secondary)]">
                      {formatAuditDetail(entry.detail)}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}

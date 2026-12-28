import { useNavigate } from 'react-router-dom';
import {
  Activity,
  ChevronDown,
  Database,
  LogOut,
  Menu,
  Moon,
  Settings,
  ShieldCheck,
  Sun,
  User,
} from 'lucide-react';
import { useAuth } from '@/app/AuthContext';
import { useDataset } from '@/app/DatasetContext';
import { useTheme } from '@/app/ThemeContext';
import {
  Badge,
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui';

export interface TopBarProps {
  activeJobCount: number;
  onOpenMobileMenu: () => void;
  onOpenJobTray: () => void;
}

const SCHEMA_PACK_LABELS: Record<string, string> = {
  builtin: '内置 5 表',
  olist: 'Olist 9 表',
  custom: '上传宽表',
};

export function TopBar({ activeJobCount, onOpenMobileMenu, onOpenJobTray }: TopBarProps) {
  const navigate = useNavigate();
  const { user, isAdmin, logout } = useAuth();
  const { datasets, activeDatasetId, activeDataset, setActiveDatasetId, isLoading } = useDataset();
  const { theme, toggleTheme } = useTheme();

  const handleLogout = async () => {
    await logout();
    navigate('/login', { replace: true });
  };

  const displayName = user?.display_name || user?.username || '用户';

  return (
    <header className="sticky top-0 z-30 flex h-14 shrink-0 items-center justify-between gap-3 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]/95 px-4 backdrop-blur-xs">
      <div className="flex min-w-0 items-center gap-3">
        <Button
          variant="ghost"
          size="icon"
          onClick={onOpenMobileMenu}
          className="lg:hidden"
          aria-label="打开导航菜单"
        >
          <Menu className="h-5 w-5" />
        </Button>

        <div className="flex min-w-0 items-center gap-2">
          <Database className="hidden h-4 w-4 shrink-0 text-[var(--text-muted)] sm:block" />
          <Select
            value={activeDatasetId || undefined}
            onValueChange={setActiveDatasetId}
            disabled={isLoading || datasets.length === 0}
          >
            <SelectTrigger className="h-8 w-[190px] sm:w-[260px]" aria-label="切换激活数据集">
              <SelectValue placeholder={isLoading ? '加载数据集...' : '选择数据集'} />
            </SelectTrigger>
            <SelectContent>
              {datasets.map((ds) => {
                const processing = ds.status === 'processing';
                return (
                  <SelectItem key={ds.id} value={ds.id} disabled={processing}>
                    <span className="flex items-center gap-2">
                      <span className="truncate">{ds.name}</span>
                      <span className="text-xs text-[var(--text-muted)]">
                        ({SCHEMA_PACK_LABELS[ds.schema_pack] || ds.schema_pack}
                        {processing ? ' · 处理中' : ''})
                      </span>
                    </span>
                  </SelectItem>
                );
              })}
            </SelectContent>
          </Select>

          {activeDataset && (
            <Badge
              variant={activeDataset.schema_pack === 'olist' ? 'purple' : activeDataset.schema_pack === 'custom' ? 'info' : 'default'}
              className="hidden shrink-0 md:inline-flex"
            >
              {SCHEMA_PACK_LABELS[activeDataset.schema_pack] || activeDataset.schema_pack}
            </Badge>
          )}
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-1.5">
        <Button
          variant="outline"
          size="sm"
          onClick={onOpenJobTray}
          className="relative gap-1.5"
          aria-label="打开异步任务托盘"
        >
          <Activity
            className={
              activeJobCount > 0
                ? 'h-4 w-4 animate-pulse text-[var(--accent)]'
                : 'h-4 w-4 text-[var(--text-muted)]'
            }
          />
          <span className="hidden sm:inline">任务</span>
          {activeJobCount > 0 && (
            <span className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-[var(--accent)] px-1 text-[10px] font-semibold text-white tabular-nums">
              {activeJobCount}
            </span>
          )}
        </Button>

        <Button
          variant="ghost"
          size="icon"
          onClick={toggleTheme}
          aria-label={theme === 'dark' ? '切换浅色模式' : '切换暗色模式'}
          title={theme === 'dark' ? '切换浅色模式' : '切换暗色模式'}
        >
          {theme === 'dark' ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
        </Button>

        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="sm" className="gap-1.5 pl-2 pr-2.5">
              <span className="flex h-6 w-6 items-center justify-center rounded-full bg-[var(--accent-soft)] text-xs font-semibold text-[var(--accent)]">
                {displayName.slice(0, 1).toUpperCase()}
              </span>
              <span className="hidden max-w-[100px] truncate text-sm sm:inline">{displayName}</span>
              <ChevronDown className="h-3.5 w-3.5 text-[var(--text-muted)]" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuLabel>
              <div className="font-medium text-[var(--text-primary)]">{displayName}</div>
              <div className="text-[11px] text-[var(--text-muted)]">
                @{user?.username || '—'} · {isAdmin ? '管理员' : '成员'}
              </div>
            </DropdownMenuLabel>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={() => navigate('/settings/profile')}>
              <User className="h-4 w-4 text-[var(--text-muted)]" />
              个人资料
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => navigate('/settings/security')}>
              <Settings className="h-4 w-4 text-[var(--text-muted)]" />
              账户安全与配额
            </DropdownMenuItem>
            {isAdmin && (
              <DropdownMenuItem onSelect={() => navigate('/admin/users')}>
                <ShieldCheck className="h-4 w-4 text-[var(--text-muted)]" />
                用户管理
              </DropdownMenuItem>
            )}
            <DropdownMenuSeparator />
            <DropdownMenuItem
              onSelect={() => void handleLogout()}
              className="text-[var(--danger)] focus:text-[var(--danger)]"
            >
              <LogOut className="h-4 w-4" />
              退出登录
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </header>
  );
}

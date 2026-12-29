import { NavLink } from 'react-router-dom';
import {
  Activity,
  BarChart3,
  Database,
  FileSpreadsheet,
  FileText,
  MessageSquareText,
  MessageSquareWarning,
  Settings,
  ShieldCheck,
  Sparkles,
  X,
} from 'lucide-react';
import { useAuth } from '@/app/AuthContext';
import { cn } from '@/lib/cn';

interface NavItem {
  to: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  badge?: number;
  adminOnly?: boolean;
}

interface NavGroup {
  title: string;
  items: NavItem[];
}

export interface SidebarProps {
  activeJobCount: number;
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

export function Sidebar({ activeJobCount, mobileOpen, onCloseMobile }: SidebarProps) {
  const { isAdmin } = useAuth();

  const groups: NavGroup[] = [
    {
      title: '分析',
      items: [
        { to: '/overview', label: '经营总览', icon: BarChart3 },
        { to: '/chat', label: '智能问数', icon: MessageSquareText },
        { to: '/reports', label: '报告中心', icon: FileText },
      ],
    },
    {
      title: '数据',
      items: [
        { to: '/datasets', label: '数据集管理', icon: Database },
        { to: '/datasets/import', label: '导入向导', icon: FileSpreadsheet },
      ],
    },
    {
      title: '系统',
      items: [
        { to: '/jobs', label: '任务中心', icon: Activity, badge: activeJobCount },
        { to: '/settings', label: '账户设置', icon: Settings },
        { to: '/admin/users', label: '用户管理', icon: ShieldCheck, adminOnly: true },
        { to: '/admin/feedback', label: 'Badcase 反馈', icon: MessageSquareWarning, adminOnly: true },
      ],
    },
  ];

  const navBody = (
    <div className="flex h-full flex-col bg-[var(--bg-sidebar)] text-[var(--text-sidebar)]">
      <div className="flex h-14 items-center justify-between border-b border-white/10 px-4">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-600 text-white shadow-sm">
            <Sparkles className="h-4 w-4" />
          </div>
          <div className="leading-tight">
            <div className="text-sm font-semibold tracking-tight text-white">AI Analytics</div>
            <div className="text-[11px] text-slate-400">电商智能分析工作台</div>
          </div>
        </div>
        <button
          type="button"
          onClick={onCloseMobile}
          className="rounded-md p-1 text-slate-400 hover:bg-white/10 hover:text-white lg:hidden cursor-pointer"
          aria-label="关闭侧边栏"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <nav className="flex-1 space-y-5 overflow-y-auto px-3 py-4">
        {groups.map((group) => {
          const visibleItems = group.items.filter((item) => !item.adminOnly || isAdmin);
          if (visibleItems.length === 0) return null;
          return (
            <div key={group.title} className="space-y-1">
              <div className="px-2.5 text-[11px] font-medium uppercase tracking-wider text-slate-400">
                {group.title}
              </div>
              {visibleItems.map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={item.to === '/datasets'}
                    onClick={onCloseMobile}
                    className={({ isActive }) =>
                      cn(
                        'flex items-center justify-between rounded-lg px-2.5 py-2 text-sm font-medium transition-colors',
                        isActive
                          ? 'bg-blue-600/90 text-white shadow-xs'
                          : 'text-slate-300 hover:bg-white/10 hover:text-white'
                      )
                    }
                  >
                    <span className="flex items-center gap-2.5 truncate">
                      <Icon className="h-4 w-4 shrink-0" />
                      <span className="truncate">{item.label}</span>
                    </span>
                    {item.badge !== undefined && item.badge > 0 && (
                      <span className="ml-2 inline-flex min-w-[20px] items-center justify-center rounded-full bg-blue-500/25 px-1.5 py-0.5 text-[11px] font-semibold text-blue-200 tabular-nums">
                        {item.badge}
                      </span>
                    )}
                  </NavLink>
                );
              })}
            </div>
          );
        })}
      </nav>

      <div className="border-t border-white/10 px-4 py-3 text-[11px] text-slate-400">
        Phase 3 · 离线安全架构
      </div>
    </div>
  );

  return (
    <>
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 lg:block">{navBody}</aside>
      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div className="fixed inset-0 bg-slate-950/60" onClick={onCloseMobile} />
          <aside className="relative z-10 w-64 max-w-[80vw]">{navBody}</aside>
        </div>
      )}
    </>
  );
}

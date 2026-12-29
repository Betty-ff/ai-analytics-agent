import { Navigate, Outlet, createBrowserRouter, useLocation, useNavigate } from 'react-router-dom';
import { Compass, ShieldAlert } from 'lucide-react';
import { useAuth } from './AuthContext';
import { AppShell } from '@/components/layout/AppShell';
import { EmptyState, PageSkeleton } from '@/components/feedback';
import { Button } from '@/components/ui';
import { LoginPage } from '@/features/auth/LoginPage';
import { OverviewPage } from '@/features/overview/OverviewPage';
import { ChatPage } from '@/features/chat/ChatPage';
import { DatasetsPage } from '@/features/datasets/DatasetsPage';
import { DatasetImportPage } from '@/features/datasets/DatasetImportPage';
import { ReportsPage } from '@/features/reports/ReportsPage';
import { JobsPage } from '@/features/jobs/JobsPage';
import { SettingsPage } from '@/features/account/SettingsPage';
import { AdminUsersPage } from '@/features/account/AdminUsersPage';
import { AdminFeedbackPage } from '@/features/account/AdminFeedbackPage';

function AuthGuard() {
  const { isAuthenticated, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return (
      <div className="mx-auto max-w-5xl p-8">
        <PageSkeleton cards={4} rows={4} />
      </div>
    );
  }

  if (!isAuthenticated) {
    const redirect = `${location.pathname}${location.search}`;
    return <Navigate to={`/login?redirect=${encodeURIComponent(redirect)}`} replace />;
  }

  return <Outlet />;
}

function AdminGuard() {
  const { isAdmin } = useAuth();
  const navigate = useNavigate();

  if (!isAdmin) {
    return (
      <div className="mx-auto max-w-lg py-16">
        <EmptyState
          icon={<ShieldAlert className="h-6 w-6 text-[var(--danger)]" />}
          title="403 · 无权访问"
          description="该页面仅对平台管理员（admin）开放。"
          action={<Button onClick={() => navigate('/overview')}>返回经营总览</Button>}
        />
      </div>
    );
  }

  return <Outlet />;
}

function NotFoundPage() {
  const navigate = useNavigate();
  return (
    <div className="mx-auto max-w-lg py-16">
      <EmptyState
        icon={<Compass className="h-6 w-6" />}
        title="404 · 页面不存在"
        description="您访问的地址不存在或已迁移，请返回经营总览继续操作。"
        action={<Button onClick={() => navigate('/overview')}>返回经营总览</Button>}
      />
    </div>
  );
}

export const router = createBrowserRouter([
  {
    path: '/login',
    element: <LoginPage />,
  },
  {
    element: <AuthGuard />,
    children: [
      {
        element: <AppShell />,
        children: [
          { index: true, element: <Navigate to="/overview" replace /> },
          { path: '/overview', element: <OverviewPage /> },
          { path: '/chat', element: <ChatPage /> },
          { path: '/chat/:conversationId', element: <ChatPage /> },
          { path: '/reports', element: <ReportsPage /> },
          { path: '/datasets', element: <DatasetsPage /> },
          { path: '/datasets/import', element: <DatasetImportPage /> },
          { path: '/jobs', element: <JobsPage /> },
          { path: '/settings', element: <SettingsPage /> },
          { path: '/settings/:tab', element: <SettingsPage /> },
          {
            element: <AdminGuard />,
            children: [
              { path: '/admin/users', element: <AdminUsersPage /> },
              { path: '/admin/feedback', element: <AdminFeedbackPage /> },
            ],
          },
          { path: '*', element: <NotFoundPage /> },
        ],
      },
    ],
  },
]);

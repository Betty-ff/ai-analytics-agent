import * as React from 'react';
import { Outlet } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { jobsApi, queryKeys } from '@/api';
import { useAuth } from '@/app/AuthContext';
import { Sidebar } from './Sidebar';
import { TopBar } from './TopBar';
import { JobTrayDrawer } from './JobTrayDrawer';

export function AppShell() {
  const { isAuthenticated } = useAuth();
  const [mobileOpen, setMobileOpen] = React.useState(false);
  const [jobTrayOpen, setJobTrayOpen] = React.useState(false);

  const { data: jobs = [], refetch: refetchJobs } = useQuery({
    queryKey: queryKeys.jobs.all,
    queryFn: async () => (await jobsApi.list()).jobs,
    enabled: isAuthenticated,
    refetchInterval: (query) => {
      const list = query.state.data ?? [];
      const hasActive = list.some((j) => j.status === 'pending' || j.status === 'running');
      return hasActive ? 2000 : false;
    },
  });

  const activeJobCount = React.useMemo(
    () => jobs.filter((j) => j.status === 'pending' || j.status === 'running').length,
    [jobs]
  );

  return (
    <div className="flex min-h-screen bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      <Sidebar
        activeJobCount={activeJobCount}
        mobileOpen={mobileOpen}
        onCloseMobile={() => setMobileOpen(false)}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar
          activeJobCount={activeJobCount}
          onOpenMobileMenu={() => setMobileOpen(true)}
          onOpenJobTray={() => setJobTrayOpen(true)}
        />
        <main className="mx-auto w-full max-w-[1440px] flex-1 p-4 sm:p-6">
          <Outlet />
        </main>
      </div>

      <JobTrayDrawer
        open={jobTrayOpen}
        onOpenChange={setJobTrayOpen}
        jobs={jobs}
        onRefresh={() => void refetchJobs()}
      />
    </div>
  );
}

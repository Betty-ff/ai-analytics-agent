import { apiRequest } from './client';
import type { AdminUserItem, AuditLogEntry, UserProfile, WorkspaceUsage } from './types';

export const accountApi = {
  getProfile: () => apiRequest<{ profile: UserProfile }>('/account/profile'),

  updateProfile: (payload: { display_name?: string; email?: string }) =>
    apiRequest<{ profile: UserProfile }>('/account/profile', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  changePassword: (oldPassword: string, newPassword: string) =>
    apiRequest<{ token: string }>('/account/change-password', {
      method: 'POST',
      body: JSON.stringify({ old_password: oldPassword, new_password: newPassword }),
    }),

  revokeSessions: () =>
    apiRequest<{ ok: boolean }>('/account/revoke-sessions', { method: 'POST' }),

  getUsage: () => apiRequest<{ usage: WorkspaceUsage }>('/account/usage'),

  listAuditLogs: (limit = 25) =>
    apiRequest<{ logs: AuditLogEntry[] }>(`/account/audit-logs?limit=${limit}`),

  adminListUsers: () => apiRequest<{ users: AdminUserItem[] }>('/admin/users'),

  adminSetActive: (targetUserId: string, isActive: boolean) =>
    apiRequest<{ ok: boolean }>(`/admin/users/${encodeURIComponent(targetUserId)}/active`, {
      method: 'POST',
      body: JSON.stringify({ is_active: isActive }),
    }),

  adminResetPassword: (targetUserId: string, newPassword: string) =>
    apiRequest<{ ok: boolean }>(`/admin/users/${encodeURIComponent(targetUserId)}/reset-password`, {
      method: 'POST',
      body: JSON.stringify({ new_password: newPassword }),
    }),
};

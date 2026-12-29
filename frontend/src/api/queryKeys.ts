import type { OlapSceneQuery } from './types';

export const queryKeys = {
  auth: {
    me: ['auth', 'me'] as const,
  },
  datasets: {
    all: ['datasets'] as const,
  },
  overview: {
    all: ['overview'] as const,
    dashboard: (datasetId?: string) => ['overview', 'dashboard', datasetId ?? 'default'] as const,
    filters: (datasetId?: string) => ['overview', 'filters', datasetId ?? 'default'] as const,
    scenes: (datasetId: string | undefined, filters: Omit<OlapSceneQuery, 'dataset_id'>) =>
      ['overview', 'scenes', datasetId ?? 'default', filters] as const,
  },
  chat: {
    conversations: ['conversations'] as const,
    messages: (conversationId: string) => ['messages', conversationId] as const,
    feedback: (conversationId: string) => ['feedback', conversationId] as const,
  },
  reports: {
    all: ['reports'] as const,
    sections: ['reports', 'sections'] as const,
  },
  jobs: {
    all: ['jobs'] as const,
    detail: (jobId: string) => ['jobs', jobId] as const,
  },
  account: {
    profile: ['account', 'profile'] as const,
    usage: ['account', 'usage'] as const,
    auditLogs: (limit = 25) => ['account', 'audit', limit] as const,
    adminUsers: ['admin', 'users'] as const,
    adminFeedback: (status = 'all', rating = 'all', schemaPack = 'all') =>
      ['admin', 'feedback', status, rating, schemaPack] as const,
  },
};

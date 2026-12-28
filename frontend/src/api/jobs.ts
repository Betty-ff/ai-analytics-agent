import { apiRequest } from './client';
import type { JobItem } from './types';

export const jobsApi = {
  list: () => apiRequest<{ jobs: JobItem[] }>('/jobs'),

  get: (jobId: string) => apiRequest<{ job: JobItem }>(`/jobs/${encodeURIComponent(jobId)}`),

  cancel: (jobId: string) =>
    apiRequest<{ job: JobItem }>(`/jobs/${encodeURIComponent(jobId)}/cancel`, {
      method: 'POST',
    }),
};

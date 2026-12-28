import { apiRequest } from './client';
import type { CsvPreviewResponse, DatasetItem, JobItem } from './types';

export const datasetsApi = {
  list: () => apiRequest<{ datasets: DatasetItem[] }>('/datasets'),

  restoreBuiltin: () =>
    apiRequest<{ dataset: DatasetItem }>('/datasets/builtin', { method: 'POST' }),

  previewCsv: (file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return apiRequest<CsvPreviewResponse>('/datasets/preview', {
      method: 'POST',
      body: fd,
    });
  },

  uploadCsv: (
    file: File,
    overrides: Record<string, string>,
    options: { asyncMode?: boolean; timeBudget?: number } = {}
  ) => {
    const { asyncMode = true, timeBudget } = options;
    const fd = new FormData();
    fd.append('file', file);
    fd.append('column_overrides', JSON.stringify(overrides));
    if (timeBudget !== undefined && Number.isFinite(timeBudget)) {
      fd.append('time_budget', String(timeBudget));
    }
    return apiRequest<{ job?: JobItem; dataset?: DatasetItem; [key: string]: unknown }>(
      `/datasets/upload?async_mode=${asyncMode ? 'true' : 'false'}`,
      { method: 'POST', body: fd }
    );
  },
};

import { apiFetchRaw, apiRequest } from './client';
import type {
  GenerateReportPayload,
  JobItem,
  ReportItem,
  ReportSectionDef,
} from './types';

export const reportsApi = {
  listSections: () => apiRequest<{ sections: ReportSectionDef[] }>('/reports/sections'),

  list: () => apiRequest<{ reports: ReportItem[] }>('/reports'),

  generate: (payload: GenerateReportPayload) =>
    apiRequest<{ job?: JobItem; report_id?: string; [key: string]: unknown }>('/reports/generate', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  fetchPreviewHtml: async (reportId: string): Promise<string> => {
    const resp = await apiFetchRaw(`/reports/${encodeURIComponent(reportId)}/preview`);
    return await resp.text();
  },

  download: async (reportId: string, format: 'pdf' | 'md' | 'html'): Promise<void> => {
    const resp = await apiFetchRaw(
      `/reports/${encodeURIComponent(reportId)}/download?format=${format}`
    );
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `analysis_report_${reportId.slice(0, 8)}.${format}`;
    a.click();
    URL.revokeObjectURL(url);
  },

  delete: (reportId: string) =>
    apiRequest<{ ok: boolean }>(`/reports/${encodeURIComponent(reportId)}`, {
      method: 'DELETE',
    }),
};

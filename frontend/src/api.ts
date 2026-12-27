const API_BASE = '/api/v1';

export interface AuthResponse {
  token: string;
  user_id: string;
  username: string;
  display_name?: string;
  workspace_id: string;
  role: string;
  default_dataset_id: string;
}

export interface DatasetItem {
  id: string;
  name: string;
  schema_pack: string;
  row_count: number;
  status: string;
  version_hash: string;
}

export interface JobItem {
  id: string;
  job_type: string;
  status: 'pending' | 'running' | 'succeeded' | 'failed' | 'cancelled';
  progress: number;
  result: Record<string, unknown> | null;
  error_msg: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationItem {
  id: string;
  title: string;
  dataset_id: string | null;
  updated_at?: string;
}

export interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
  sql_used?: string | null;
  tool_trace?: Array<{ tool?: string; sql?: string; preview?: string }>;
}

export interface ReportItem {
  id: string;
  dataset_id: string;
  created_at: string;
  use_llm: boolean;
  sections: string[];
  pdf_path?: string | null;
  md_path?: string | null;
  html_path?: string | null;
}

async function request<T>(
  path: string,
  token: string | null,
  init: RequestInit = {}
): Promise<T> {
  const headers = new Headers(init.headers || {});
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  if (!(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const resp = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const err = await resp.json();
      detail = err.detail || detail;
    } catch {
      /* ignore */
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

export const api = {
  login: (username: string, password: string) =>
    request<AuthResponse>('/auth/login', null, {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),
  register: (username: string, password: string) =>
    request<AuthResponse>('/auth/register', null, {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),
  me: (token: string) => request<Record<string, unknown>>('/auth/me', token),
  logout: (token: string) => request<{ ok: boolean }>('/auth/logout', token, { method: 'POST' }),

  listDatasets: (token: string) => request<{ datasets: DatasetItem[] }>('/datasets', token),
  restoreBuiltin: (token: string) =>
    request<{ dataset: DatasetItem }>('/datasets/builtin', token, { method: 'POST' }),
  previewCsv: (token: string, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<Record<string, unknown>>('/datasets/preview', token, {
      method: 'POST',
      body: fd,
    });
  },
  uploadCsv: (token: string, file: File, overrides: Record<string, string>, asyncMode = true) => {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('column_overrides', JSON.stringify(overrides));
    return request<Record<string, unknown>>(
      `/datasets/upload?async_mode=${asyncMode ? 'true' : 'false'}`,
      token,
      { method: 'POST', body: fd }
    );
  },

  getDashboard: (token: string, datasetId?: string) =>
    request<Record<string, unknown>>(
      `/overview/dashboard${datasetId ? `?dataset_id=${encodeURIComponent(datasetId)}` : ''}`,
      token
    ),
  getOlapFilters: (token: string, datasetId?: string) =>
    request<Record<string, unknown>>(
      `/overview/filters${datasetId ? `?dataset_id=${encodeURIComponent(datasetId)}` : ''}`,
      token
    ),
  queryOlapScenes: (token: string, payload: Record<string, unknown>) =>
    request<Record<string, unknown>>('/overview/scenes', token, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  listConversations: (token: string) =>
    request<{ conversations: ConversationItem[] }>('/conversations', token),
  createConversation: (token: string, datasetId?: string) =>
    request<{ conversation: ConversationItem }>('/conversations', token, {
      method: 'POST',
      body: JSON.stringify({ title: '新对话', dataset_id: datasetId }),
    }),
  deleteConversation: (token: string, id: string) =>
    request<{ ok: boolean }>(`/conversations/${encodeURIComponent(id)}`, token, { method: 'DELETE' }),
  getMessages: (token: string, id: string) =>
    request<{ messages: ChatMessage[] }>(`/conversations/${encodeURIComponent(id)}/messages`, token),
  askQuestion: (token: string, question: string, datasetId?: string, conversationId?: string) =>
    request<{
      conversation_id: string;
      answer: string;
      sql_used?: string | null;
      tool_trace?: Array<{ tool?: string; sql?: string; preview?: string }>;
    }>('/chat/ask', token, {
      method: 'POST',
      body: JSON.stringify({ question, dataset_id: datasetId, conversation_id: conversationId }),
    }),

  listReports: (token: string) => request<{ reports: ReportItem[] }>('/reports', token),
  generateReport: (
    token: string,
    payload: {
      dataset_id?: string;
      sections?: string[];
      use_llm: boolean;
      force_refresh: boolean;
      async_mode: boolean;
    }
  ) =>
    request<Record<string, unknown>>('/reports/generate', token, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  async fetchReportHtml(token: string, reportId: string): Promise<string> {
    const resp = await fetch(`${API_BASE}/reports/${encodeURIComponent(reportId)}/preview`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!resp.ok) throw new Error(`预览加载失败 (${resp.status})`);
    return await resp.text();
  },
  async downloadReport(token: string, reportId: string, format: 'pdf' | 'md' | 'html'): Promise<void> {
    const resp = await fetch(
      `${API_BASE}/reports/${encodeURIComponent(reportId)}/download?format=${format}`,
      { headers: { Authorization: `Bearer ${token}` } }
    );
    if (!resp.ok) throw new Error(`下载失败 (${resp.status})`);
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `analysis_report_${reportId.slice(0, 8)}.${format}`;
    a.click();
    URL.revokeObjectURL(url);
  },

  listJobs: (token: string) => request<{ jobs: JobItem[] }>('/jobs', token),
  getJob: (token: string, id: string) =>
    request<{ job: JobItem }>(`/jobs/${encodeURIComponent(id)}`, token),
  cancelJob: (token: string, id: string) =>
    request<{ job: JobItem }>(`/jobs/${encodeURIComponent(id)}/cancel`, token, { method: 'POST' }),

  getProfile: (token: string) => request<{ profile: Record<string, unknown> }>('/account/profile', token),
  updateProfile: (token: string, displayName: string, email: string) =>
    request<{ profile: Record<string, unknown> }>('/account/profile', token, {
      method: 'PATCH',
      body: JSON.stringify({ display_name: displayName, email }),
    }),
  changePassword: (token: string, oldPassword: string, newPassword: string) =>
    request<{ token: string }>('/account/change-password', token, {
      method: 'POST',
      body: JSON.stringify({ old_password: oldPassword, new_password: newPassword }),
    }),
  revokeSessions: (token: string) =>
    request<{ ok: boolean }>('/account/revoke-sessions', token, { method: 'POST' }),
  getUsage: (token: string) => request<{ usage: Record<string, unknown> }>('/account/usage', token),
  getAuditLogs: (token: string) =>
    request<{ logs: Array<Record<string, unknown>> }>('/account/audit-logs', token),
};

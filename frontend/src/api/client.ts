export const API_BASE = '/api/v1';
export const TOKEN_STORAGE_KEY = 'analytics_token';

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

type UnauthorizedHandler = () => void;
const unauthorizedListeners = new Set<UnauthorizedHandler>();

export function onUnauthorized(listener: UnauthorizedHandler): () => void {
  unauthorizedListeners.add(listener);
  return () => {
    unauthorizedListeners.delete(listener);
  };
}

function notifyUnauthorized(): void {
  for (const listener of unauthorizedListeners) {
    try {
      listener();
    } catch {
      /* ignore listener errors */
    }
  }
}

export function getStoredToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setStoredToken(token: string | null): void {
  try {
    if (token) {
      localStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    /* ignore storage errors */
  }
}

export interface RequestOptions extends RequestInit {
  /** Skip Bearer token injection (e.g. login/register). */
  anonymous?: boolean;
  /** Override token explicitly for this request. */
  token?: string | null;
}

async function parseErrorDetail(resp: Response): Promise<string> {
  let detail = `HTTP ${resp.status}`;
  try {
    const data = await resp.json();
    if (data && typeof data.detail === 'string' && data.detail.trim()) {
      detail = data.detail;
    }
  } catch {
    /* non-JSON body */
  }
  return detail;
}

export async function apiFetchRaw(path: string, options: RequestOptions = {}): Promise<Response> {
  const { anonymous = false, token: explicitToken, headers: initHeaders, ...rest } = options;
  const headers = new Headers(initHeaders || {});
  const token = anonymous ? null : (explicitToken !== undefined ? explicitToken : getStoredToken());

  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  if (!(rest.body instanceof FormData) && rest.body !== undefined && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  const resp = await fetch(`${API_BASE}${path}`, { ...rest, headers });

  if (resp.status === 401 && !anonymous) {
    notifyUnauthorized();
  }
  if (!resp.ok) {
    const detail = await parseErrorDetail(resp);
    throw new ApiError(resp.status, detail);
  }
  return resp;
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const resp = await apiFetchRaw(path, options);
  return (await resp.json()) as T;
}

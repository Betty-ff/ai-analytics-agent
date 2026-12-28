import { apiRequest } from './client';
import type { AuthMeResponse, AuthResponse } from './types';

export const authApi = {
  login: (username: string, password: string) =>
    apiRequest<AuthResponse>('/auth/login', {
      method: 'POST',
      anonymous: true,
      body: JSON.stringify({ username, password }),
    }),

  register: (username: string, password: string) =>
    apiRequest<AuthResponse>('/auth/register', {
      method: 'POST',
      anonymous: true,
      body: JSON.stringify({ username, password }),
    }),

  me: () => apiRequest<AuthMeResponse>('/auth/me'),

  logout: () => apiRequest<{ ok: boolean }>('/auth/logout', { method: 'POST' }),
};

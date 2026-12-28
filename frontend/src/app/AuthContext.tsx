import * as React from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import {
  authApi,
  getStoredToken,
  onUnauthorized,
  setStoredToken,
  type AuthResponse,
  type UserProfile,
} from '@/api';

interface AuthContextValue {
  token: string | null;
  user: UserProfile | null;
  workspaceId: string | null;
  defaultDatasetId: string | null;
  isAuthenticated: boolean;
  isAdmin: boolean;
  isLoading: boolean;
  login: (username: string, password: string) => Promise<AuthResponse>;
  register: (username: string, password: string) => Promise<AuthResponse>;
  logout: (options?: { silent?: boolean; skipApi?: boolean }) => Promise<void>;
  setToken: (newToken: string) => void;
  refreshMe: () => Promise<void>;
}

const AuthContext = React.createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const queryClient = useQueryClient();
  const [token, setTokenState] = React.useState<string | null>(() => getStoredToken());
  const [user, setUser] = React.useState<UserProfile | null>(null);
  const [workspaceId, setWorkspaceId] = React.useState<string | null>(null);
  const [defaultDatasetId, setDefaultDatasetId] = React.useState<string | null>(null);
  const [isLoading, setIsLoading] = React.useState<boolean>(() => Boolean(getStoredToken()));

  const clearSession = React.useCallback(() => {
    setStoredToken(null);
    setTokenState(null);
    setUser(null);
    setWorkspaceId(null);
    setDefaultDatasetId(null);
    queryClient.clear();
  }, [queryClient]);

  const refreshMe = React.useCallback(async () => {
    const activeToken = getStoredToken();
    if (!activeToken) {
      setIsLoading(false);
      return;
    }
    setIsLoading(true);
    try {
      const me = await authApi.me();
      setUser(me.user);
      setWorkspaceId(me.workspace_id);
      setDefaultDatasetId(me.default_dataset_id);
    } catch {
      clearSession();
    } finally {
      setIsLoading(false);
    }
  }, [clearSession]);

  React.useEffect(() => {
    if (token) {
      void refreshMe();
    } else {
      setIsLoading(false);
    }
  }, [token, refreshMe]);

  React.useEffect(() => {
    return onUnauthorized(() => {
      if (getStoredToken()) {
        clearSession();
        toast.error('登录状态已过期，请重新登录');
      }
    });
  }, [clearSession]);

  const applyAuthResponse = React.useCallback((res: AuthResponse) => {
    setStoredToken(res.token);
    setTokenState(res.token);
    setWorkspaceId(res.workspace_id);
    setDefaultDatasetId(res.default_dataset_id);
    setUser({
      user_id: res.user_id,
      username: res.username,
      display_name: res.display_name || res.username,
      email: '',
      role: res.role,
      is_active: true,
      created_at: '',
      last_login_at: '',
    });
  }, []);

  const login = React.useCallback(
    async (username: string, password: string) => {
      const res = await authApi.login(username.trim(), password);
      applyAuthResponse(res);
      return res;
    },
    [applyAuthResponse]
  );

  const register = React.useCallback(
    async (username: string, password: string) => {
      const res = await authApi.register(username.trim(), password);
      applyAuthResponse(res);
      return res;
    },
    [applyAuthResponse]
  );

  const logout = React.useCallback(
    async (options: { silent?: boolean; skipApi?: boolean } = {}) => {
      if (!options.skipApi && getStoredToken()) {
        try {
          await authApi.logout();
        } catch {
          /* ignore logout network errors */
        }
      }
      clearSession();
      if (!options.silent) {
        toast.success('已退出登录');
      }
    },
    [clearSession]
  );

  const setToken = React.useCallback((newToken: string) => {
    setStoredToken(newToken);
    setTokenState(newToken);
  }, []);

  const value = React.useMemo<AuthContextValue>(
    () => ({
      token,
      user,
      workspaceId,
      defaultDatasetId,
      isAuthenticated: Boolean(token),
      isAdmin: user?.role === 'admin',
      isLoading,
      login,
      register,
      logout,
      setToken,
      refreshMe,
    }),
    [token, user, workspaceId, defaultDatasetId, isLoading, login, register, logout, setToken, refreshMe]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = React.useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}

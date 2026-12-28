import * as React from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  BarChart3,
  Eye,
  EyeOff,
  FileText,
  Lock,
  Moon,
  ShieldCheck,
  Sparkles,
  Sun,
  User,
} from 'lucide-react';
import { toast } from 'sonner';
import { ApiError } from '@/api';
import { useAuth } from '@/app/AuthContext';
import { useTheme } from '@/app/ThemeContext';
import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Tabs,
  TabsList,
  TabsTrigger,
} from '@/components/ui';

export function LoginPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const { isAuthenticated, login, register } = useAuth();
  const { theme, toggleTheme } = useTheme();

  const [mode, setMode] = React.useState<'login' | 'register'>('login');
  const [username, setUsername] = React.useState('');
  const [password, setPassword] = React.useState('');
  const [confirmPassword, setConfirmPassword] = React.useState('');
  const [showPassword, setShowPassword] = React.useState(false);
  const [submitting, setSubmitting] = React.useState(false);
  const [errorMsg, setErrorMsg] = React.useState('');

  const redirectTarget = React.useMemo(() => {
    const raw = searchParams.get('redirect') || '/overview';
    return raw.startsWith('/') && !raw.startsWith('//') ? raw : '/overview';
  }, [searchParams]);

  React.useEffect(() => {
    if (isAuthenticated) {
      navigate(redirectTarget, { replace: true });
    }
  }, [isAuthenticated, navigate, redirectTarget]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');

    const trimmedUser = username.trim();
    if (!trimmedUser) {
      setErrorMsg('请输入用户名');
      return;
    }
    if (!password) {
      setErrorMsg('请输入密码');
      return;
    }
    if (mode === 'register') {
      if (password.length < 8) {
        setErrorMsg('注册密码长度不能少于 8 位');
        return;
      }
      if (password !== confirmPassword) {
        setErrorMsg('两次输入的密码不一致');
        return;
      }
    }

    setSubmitting(true);
    try {
      if (mode === 'login') {
        await login(trimmedUser, password);
        toast.success('登录成功');
      } else {
        await register(trimmedUser, password);
        toast.success('注册成功，已为您准备内置电商数据集');
      }
      navigate(redirectTarget, { replace: true });
    } catch (err) {
      const msg = err instanceof ApiError ? err.detail : err instanceof Error ? err.message : '操作失败';
      setErrorMsg(msg);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="relative flex min-h-screen flex-col bg-[var(--bg-canvas)] text-[var(--text-primary)] lg:flex-row">
      <div className="absolute right-4 top-4 z-10">
        <Button
          variant="outline"
          size="icon"
          onClick={toggleTheme}
          aria-label={theme === 'dark' ? '切换浅色模式' : '切换暗色模式'}
        >
          {theme === 'dark' ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
        </Button>
      </div>

      {/* Left value proposition column */}
      <div className="flex flex-col justify-between bg-slate-950 p-8 text-slate-100 lg:w-[46%] lg:p-12">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-blue-600 text-white shadow-md">
            <Sparkles className="h-5 w-5" />
          </div>
          <div>
            <div className="text-lg font-semibold tracking-tight text-white">
              电商 AI 数据分析平台
            </div>
            <div className="text-xs text-slate-400">AI Analytics Agent · Phase 3</div>
          </div>
        </div>

        <div className="my-10 space-y-6 lg:my-0">
          <h1 className="text-2xl font-bold leading-snug tracking-tight text-white sm:text-3xl">
            可信问数、多维看板与智能报告一体化工作台
          </h1>
          <p className="text-sm leading-relaxed text-slate-300">
            面向电商运营与数据分析团队：登录后即载入内置 3,000 订单数据集，支持随时上传自有 CSV 与
            Olist 多表基准，所有分析在租户隔离沙箱内安全执行。
          </p>

          <div className="grid gap-3.5 pt-2">
            <div className="flex items-start gap-3 rounded-xl border border-white/10 bg-white/5 p-3.5">
              <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-emerald-400" />
              <div>
                <div className="text-sm font-medium text-white">三层受控问数与推理溯源</div>
                <div className="text-xs text-slate-400">
                  受控指标 → 语义组合引擎 → 只读 Text-to-SQL，展开即可核对 SQL 与工具调用。
                </div>
              </div>
            </div>

            <div className="flex items-start gap-3 rounded-xl border border-white/10 bg-white/5 p-3.5">
              <BarChart3 className="mt-0.5 h-5 w-5 shrink-0 text-blue-400" />
              <div>
                <div className="text-sm font-medium text-white">多维 OLAP 经营总览与一键诊断</div>
                <div className="text-xs text-slate-400">
                  本地离线 ECharts 看板直连 GMV / 退货诊断工作流，从发现异常直达归因建议。
                </div>
              </div>
            </div>

            <div className="flex items-start gap-3 rounded-xl border border-white/10 bg-white/5 p-3.5">
              <FileText className="mt-0.5 h-5 w-5 shrink-0 text-violet-400" />
              <div>
                <div className="text-sm font-medium text-white">异步 AutoML 管道与安全报告中心</div>
                <div className="text-xs text-slate-400">
                  后台执行 CSV 清洗、RFM 分群、模型对比与 PDF/MD 报告生成，不阻塞日常浏览。
                </div>
              </div>
            </div>
          </div>
        </div>

        <div className="text-xs text-slate-500">
          FastAPI REST API · React 18 SPA · 多租户 Token 鉴权
        </div>
      </div>

      {/* Right authentication card */}
      <div className="flex flex-1 items-center justify-center p-6 sm:p-10">
        <Card className="w-full max-w-md shadow-md">
          <CardHeader className="space-y-3">
            <Tabs
              value={mode}
              onValueChange={(val) => {
                setMode(val as 'login' | 'register');
                setErrorMsg('');
              }}
            >
              <TabsList className="grid w-full grid-cols-2">
                <TabsTrigger value="login">账号登录</TabsTrigger>
                <TabsTrigger value="register">注册新账号</TabsTrigger>
              </TabsList>
            </Tabs>
            <div>
              <CardTitle>{mode === 'login' ? '欢迎回来' : '创建专属工作空间'}</CardTitle>
              <CardDescription className="mt-1">
                {mode === 'login'
                  ? '输入账号密码以进入你的数据工作台'
                  : '注册后将自动分配独立租户空间并初始化内置演示数据'}
              </CardDescription>
            </div>
          </CardHeader>

          <CardContent>
            <form onSubmit={handleSubmit} className="space-y-4">
              <div className="space-y-1.5">
                <label htmlFor="auth-username" className="text-xs font-medium text-[var(--text-secondary)]">
                  用户名
                </label>
                <div className="relative">
                  <User className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[var(--text-muted)]" />
                  <Input
                    id="auth-username"
                    autoComplete="username"
                    placeholder="请输入用户名"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    className="pl-9"
                    disabled={submitting}
                  />
                </div>
              </div>

              <div className="space-y-1.5">
                <label htmlFor="auth-password" className="text-xs font-medium text-[var(--text-secondary)]">
                  密码
                </label>
                <div className="relative">
                  <Lock className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[var(--text-muted)]" />
                  <Input
                    id="auth-password"
                    type={showPassword ? 'text' : 'password'}
                    autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                    placeholder={mode === 'register' ? '至少 8 位字符' : '请输入密码'}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="pl-9 pr-9"
                    disabled={submitting}
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((prev) => !prev)}
                    className="absolute right-2.5 top-2 text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer"
                    aria-label={showPassword ? '隐藏密码' : '显示密码'}
                  >
                    {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </div>

              {mode === 'register' && (
                <div className="space-y-1.5">
                  <label htmlFor="auth-confirm" className="text-xs font-medium text-[var(--text-secondary)]">
                    确认密码
                  </label>
                  <div className="relative">
                    <Lock className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[var(--text-muted)]" />
                    <Input
                      id="auth-confirm"
                      type={showPassword ? 'text' : 'password'}
                      autoComplete="new-password"
                      placeholder="请再次输入密码"
                      value={confirmPassword}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                      className="pl-9"
                      disabled={submitting}
                    />
                  </div>
                </div>
              )}

              {errorMsg && (
                <div
                  role="alert"
                  className="rounded-lg border border-[var(--danger)]/30 bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)]"
                >
                  {errorMsg}
                </div>
              )}

              <Button type="submit" className="w-full" size="lg" disabled={submitting}>
                {submitting ? '提交中...' : mode === 'login' ? '登录工作台' : '注册并进入'}
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

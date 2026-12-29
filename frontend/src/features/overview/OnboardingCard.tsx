import { useState } from 'react';
import { Link } from 'react-router-dom';
import { BarChart3, MessageSquareText, UploadCloud, X, ArrowRight, Sparkles } from 'lucide-react';
import { Button, Card, CardContent } from '@/components/ui';

const ONBOARDING_DISMISSED_KEY = 'analytics_onboarding_dismissed';

function readDismissed(): boolean {
  try {
    return localStorage.getItem(ONBOARDING_DISMISSED_KEY) === '1';
  } catch {
    return false;
  }
}

export function OnboardingCard() {
  const [dismissed, setDismissed] = useState<boolean>(readDismissed);

  if (dismissed) return null;

  const handleDismiss = () => {
    setDismissed(true);
    try {
      localStorage.setItem(ONBOARDING_DISMISSED_KEY, '1');
    } catch {
      /* ignore */
    }
  };

  return (
    <Card className="relative overflow-hidden border-[var(--accent)]/25 bg-[var(--accent-soft)]/45">
      <CardContent className="p-5">
        <div className="mb-4 flex items-start justify-between gap-3">
          <div className="flex items-center gap-2">
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-[var(--accent)] text-[var(--accent-foreground)]">
              <Sparkles className="h-4 w-4" />
            </span>
            <div>
              <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                欢迎使用 AI 电商数据分析工作台 · 快速上手 3 步走
              </h2>
              <p className="text-xs text-[var(--text-muted)]">
                从多维经营指标出发，结合三层可信问数与自有 CSV 导入完成分析闭环
              </p>
            </div>
          </div>
          <Button
            variant="ghost"
            size="icon"
            onClick={handleDismiss}
            aria-label="关闭新手引导"
            title="不再显示引导卡"
            className="h-7 w-7 shrink-0 text-[var(--text-muted)] hover:text-[var(--text-primary)]"
          >
            <X className="h-4 w-4" />
          </Button>
        </div>

        <div className="grid gap-3 md:grid-cols-3">
          <div className="flex flex-col justify-between rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5">
            <div className="space-y-1">
              <div className="flex items-center gap-2 text-xs font-semibold text-[var(--accent)]">
                <BarChart3 className="h-3.5 w-3.5" />
                <span>① 查看核心指标</span>
              </div>
              <p className="text-xs leading-relaxed text-[var(--text-secondary)]">
                浏览下方 6 项核心 KPI 与多维图表，支持按时间粒度、品类、地区与渠道实时切片。
              </p>
            </div>
            <div className="mt-3 text-[11px] font-medium text-[var(--text-muted)]">
              当前页面即可查看
            </div>
          </div>

          <div className="flex flex-col justify-between rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5">
            <div className="space-y-1">
              <div className="flex items-center gap-2 text-xs font-semibold text-[var(--accent)]">
                <MessageSquareText className="h-3.5 w-3.5" />
                <span>② 试问一个问题</span>
              </div>
              <p className="text-xs leading-relaxed text-[var(--text-secondary)]">
                使用自然语言追问指标波动，查看 L1/L2/L3 路由层级、只读 SQL 与诊断结论。
              </p>
            </div>
            <div className="mt-3">
              <Link
                to="/chat"
                className="inline-flex items-center gap-1 text-xs font-medium text-[var(--accent)] hover:underline"
              >
                前往智能问数
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>
          </div>

          <div className="flex flex-col justify-between rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5">
            <div className="space-y-1">
              <div className="flex items-center gap-2 text-xs font-semibold text-[var(--accent)]">
                <UploadCloud className="h-3.5 w-3.5" />
                <span>③ 导入自有 CSV</span>
              </div>
              <p className="text-xs leading-relaxed text-[var(--text-secondary)]">
                通过三步导入向导自动识别编码与字段角色，异步完成清洗、建模与看板切换。
              </p>
            </div>
            <div className="mt-3">
              <Link
                to="/datasets/import"
                className="inline-flex items-center gap-1 text-xs font-medium text-[var(--accent)] hover:underline"
              >
                导入 CSV 数据
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

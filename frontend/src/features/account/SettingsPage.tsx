import { useParams } from 'react-router-dom';
import { Settings } from 'lucide-react';
import { Badge } from '@/components/ui';
import { EmptyState, PageHeader } from '@/components/feedback';

export function SettingsPage() {
  const { tab = 'profile' } = useParams();

  return (
    <div>
      <PageHeader
        title="账户设置"
        description="管理个人资料、修改密码、强制下线设备、查看空间配额与审计日志"
        badge={<Badge variant="neutral">当前标签：{tab}</Badge>}
      />
      <EmptyState
        icon={<Settings className="h-5 w-5" />}
        title="用户中心 4 标签页（F4 交付模块）"
        description="F4 将在此实现个人资料、账户安全（无缝刷新 Token 改密 / 吊销全部会话）、工作空间用量与审计日志表格。"
      />
    </div>
  );
}

import { ShieldCheck } from 'lucide-react';
import { EmptyState, PageHeader } from '@/components/feedback';

export function AdminUsersPage() {
  return (
    <div>
      <PageHeader
        title="用户管理"
        description="平台管理员专用：搜索租户账号、启停用户状态与重置密码"
      />
      <EmptyState
        icon={<ShieldCheck className="h-5 w-5" />}
        title="管理员控制台（F4 交付模块）"
        description="仅 role=admin 可见与访问；F4 将在此接入 /api/v1/admin/users 列表、启停确认与密码重置弹窗。"
      />
    </div>
  );
}

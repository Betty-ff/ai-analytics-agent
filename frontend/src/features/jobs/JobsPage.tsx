import { Activity } from 'lucide-react';
import { EmptyState, PageHeader } from '@/components/feedback';

export function JobsPage() {
  return (
    <div>
      <PageHeader
        title="异步任务中心"
        description="查看数据导入 ETL 与分析报告生成的实时进度、错误详情与取消操作"
      />
      <EmptyState
        icon={<Activity className="h-5 w-5" />}
        title="异步任务监控队列（F4 交付模块）"
        description="F1 已在顶栏任务托盘接入 2 秒自动轮询；F4 将补全完整任务表格、失败原因展开、取消任务与完成直达 Toast。"
      />
    </div>
  );
}

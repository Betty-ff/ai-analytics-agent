import { FileText } from 'lucide-react';
import { useDataset } from '@/app/DatasetContext';
import { Badge } from '@/components/ui';
import { EmptyState, PageHeader } from '@/components/feedback';

export function ReportsPage() {
  const { activeDataset } = useDataset();

  return (
    <div>
      <PageHeader
        title="报告中心"
        description="自定义章节组合、可选 AI 叙事点评、安全沙箱预览与多格式导出"
        badge={activeDataset ? <Badge variant="default">{activeDataset.name}</Badge> : null}
      />
      <EmptyState
        icon={<FileText className="h-5 w-5" />}
        title="分析报告中心（F3 交付模块）"
        description="F3 将在此挂载动态章节多选网格、异步生成配置、历史报告卡片列表、沙箱预览抽屉以及 PDF/MD/HTML 下载与删除。"
      />
    </div>
  );
}

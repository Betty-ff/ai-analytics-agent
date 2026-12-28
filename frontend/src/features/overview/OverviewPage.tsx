import { BarChart3 } from 'lucide-react';
import { useDataset } from '@/app/DatasetContext';
import { Badge } from '@/components/ui';
import { EmptyState, PageHeader } from '@/components/feedback';

export function OverviewPage() {
  const { activeDataset } = useDataset();

  return (
    <div>
      <PageHeader
        title="经营总览"
        description="多维 OLAP 经营看板、6 核心 KPI 与一键异常诊断入口"
        badge={
          activeDataset ? (
            <Badge variant="default">
              {activeDataset.name} ({activeDataset.schema_pack})
            </Badge>
          ) : null
        }
      />
      <EmptyState
        icon={<BarChart3 className="h-5 w-5" />}
        title="经营总览（F2 交付模块）"
        description="F1 底座已冻结 API 与 EChartBox 主题契约。F2 将在此挂载 3 步引导卡、多维筛选条、6 张 KPI 卡片（含 GMV / 退货诊断快捷入口）与 6 张离线 ECharts 图表。"
      />
    </div>
  );
}

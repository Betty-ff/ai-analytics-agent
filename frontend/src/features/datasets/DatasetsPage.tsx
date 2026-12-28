import { useNavigate } from 'react-router-dom';
import { Database, Upload } from 'lucide-react';
import { useDataset } from '@/app/DatasetContext';
import { Badge, Button } from '@/components/ui';
import { EmptyState, PageHeader } from '@/components/feedback';

export function DatasetsPage() {
  const navigate = useNavigate();
  const { datasets } = useDataset();

  return (
    <div>
      <PageHeader
        title="数据集管理"
        description="管理工作空间内的内置演示数据、Olist 基准与上传宽表数据集"
        badge={<Badge variant="neutral">共 {datasets.length} 个数据集</Badge>}
        actions={
          <Button onClick={() => navigate('/datasets/import')}>
            <Upload className="h-4 w-4" />
            导入新数据
          </Button>
        }
      />
      <EmptyState
        icon={<Database className="h-5 w-5" />}
        title="数据集目录（F3 交付模块）"
        description="F3 将在此展示完整数据集卡片列表、状态标签、设为当前、恢复内置数据集以及跳转总览/问数。"
      />
    </div>
  );
}

import { useNavigate } from 'react-router-dom';
import { ArrowLeft, FileSpreadsheet } from 'lucide-react';
import { Button } from '@/components/ui';
import { EmptyState, PageHeader } from '@/components/feedback';

export function DatasetImportPage() {
  const navigate = useNavigate();

  return (
    <div>
      <PageHeader
        title="CSV 数据导入向导"
        description="三步完成上传预览、30 种标准电商字段映射校验与异步 AutoML 建模"
        actions={
          <Button variant="outline" onClick={() => navigate('/datasets')}>
            <ArrowLeft className="h-4 w-4" />
            返回数据集列表
          </Button>
        }
      />
      <EmptyState
        icon={<FileSpreadsheet className="h-5 w-5" />}
        title="三步导入向导（F3 交付模块）"
        description="F3 将在此实现 Step 1 CSV 上传预览 → Step 2 可编辑字段映射表与必填校验 → Step 3 异步 ETL 提交与任务托盘联动。"
      />
    </div>
  );
}

import { useParams, useSearchParams } from 'react-router-dom';
import { MessageSquareText } from 'lucide-react';
import { useDataset } from '@/app/DatasetContext';
import { Badge } from '@/components/ui';
import { EmptyState, PageHeader } from '@/components/feedback';

export function ChatPage() {
  const { conversationId } = useParams();
  const [searchParams] = useSearchParams();
  const { activeDataset } = useDataset();
  const prefill = searchParams.get('q');

  return (
    <div>
      <PageHeader
        title="智能问数"
        description="三层受控问数、RAG 检索与四步诊断工作流"
        badge={
          activeDataset ? (
            <Badge variant="info">{activeDataset.schema_pack}</Badge>
          ) : null
        }
      />
      <EmptyState
        icon={<MessageSquareText className="h-5 w-5" />}
        title="智能问数工作台（F2 交付模块）"
        description={`F2 将在此实现多会话管理、Markdown 表格渲染、可折叠推理过程（路由层级 + 可复制 SQL + 工具调用链）。${
          conversationId ? ` 当前会话：${conversationId}。` : ''
        }${prefill ? ` 预填问题：${prefill}` : ''}`}
      />
    </div>
  );
}

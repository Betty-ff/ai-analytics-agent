import * as React from 'react';
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui';
import { ROLE_LABEL_MAP } from '@/lib/columnRoles';

export interface SamplePreviewTableProps {
  columns: string[];
  rows: Array<Record<string, unknown>>;
  mapping?: Record<string, string | null | undefined>;
  title?: string;
  description?: string;
}

function formatCellValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

export function SamplePreviewTable({
  columns,
  rows,
  mapping,
  title = '数据样本预览（前 5 行）',
  description = '横向滚动可查看所有原始列与采样值，用于核对编码与字段格式。',
}: SamplePreviewTableProps) {
  const previewRows = React.useMemo(() => rows.slice(0, 5), [rows]);

  const columnToRoles = React.useMemo(() => {
    const map = new Map<string, string[]>();
    if (!mapping) return map;
    for (const [role, col] of Object.entries(mapping)) {
      if (!col || col === '__unmapped__') continue;
      const list = map.get(col) ?? [];
      list.push(ROLE_LABEL_MAP[role] || role);
      map.set(col, list);
    }
    return map;
  }, [mapping]);

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle>{title}</CardTitle>
            <CardDescription className="mt-1">{description}</CardDescription>
          </div>
          <Badge variant="neutral" className="tabular-nums">
            {columns.length} 列 · 展示 {previewRows.length} 行
          </Badge>
        </div>
      </CardHeader>
      <CardContent>
        {columns.length === 0 || previewRows.length === 0 ? (
          <div className="rounded-lg border border-dashed border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-4 py-8 text-center text-xs text-[var(--text-muted)]">
            暂无可预览的样本行数据
          </div>
        ) : (
          <div className="rounded-lg border border-[var(--border-subtle)]">
            <Table>
              <TableHeader className="bg-[var(--bg-elevated)]/60">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="w-12 whitespace-nowrap text-center tabular-nums">#</TableHead>
                  {columns.map((col) => {
                    const mappedLabels = columnToRoles.get(col);
                    return (
                      <TableHead key={col} className="min-w-[140px] whitespace-nowrap align-top py-2.5">
                        <div className="flex flex-col gap-1">
                          <span className="font-mono text-xs font-semibold text-[var(--text-primary)]">
                            {col}
                          </span>
                          {mappedLabels && mappedLabels.length > 0 && (
                            <div className="flex flex-wrap gap-1">
                              {mappedLabels.map((lbl) => (
                                <Badge key={lbl} variant="info" className="px-1.5 py-0 text-[10px]">
                                  {lbl}
                                </Badge>
                              ))}
                            </div>
                          )}
                        </div>
                      </TableHead>
                    );
                  })}
                </TableRow>
              </TableHeader>
              <TableBody>
                {previewRows.map((row, idx) => (
                  <TableRow key={idx}>
                    <TableCell className="text-center text-xs text-[var(--text-muted)] tabular-nums">
                      {idx + 1}
                    </TableCell>
                    {columns.map((col) => {
                      const raw = row[col];
                      const formatted = formatCellValue(raw);
                      const isEmpty = raw === null || raw === undefined || raw === '';
                      return (
                        <TableCell
                          key={col}
                          title={formatted}
                          className={`max-w-[240px] truncate whitespace-nowrap text-xs tabular-nums ${
                            isEmpty ? 'text-[var(--text-muted)]' : 'text-[var(--text-primary)]'
                          }`}
                        >
                          {formatted}
                        </TableCell>
                      );
                    })}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

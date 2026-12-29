import * as React from 'react';
import { AlertCircle, AlertTriangle, CheckCircle2, ChevronDown, ChevronRight, RotateCcw } from 'lucide-react';
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui';
import {
  COLUMN_ROLE_GROUPS,
  REQUIRED_COLUMN_ROLES,
  type ColumnRoleDef,
  type ColumnRoleGroup,
} from '@/lib/columnRoles';

export const UNMAPPED_SENTINEL = '__unmapped__';

export interface MappingTableProps {
  columns: string[];
  mapping: Record<string, string | null | undefined>;
  confidence: Record<string, number>;
  onChange: (role: string, csvColumn: string | null) => void;
  onResetAuto?: () => void;
}

function getConfidenceMeta(score: number): {
  label: string;
  variant: 'success' | 'warning' | 'neutral';
} {
  if (score >= 0.85) return { label: '高置信度', variant: 'success' };
  if (score >= 0.6) return { label: '中置信度', variant: 'warning' };
  return { label: '低置信度', variant: 'neutral' };
}

function RoleMappingRow({
  def,
  columns,
  selectedCol,
  confidence,
  onChange,
  duplicateCount,
}: {
  def: ColumnRoleDef;
  columns: string[];
  selectedCol: string | null;
  confidence: Record<string, number>;
  onChange: (role: string, csvColumn: string | null) => void;
  duplicateCount: number;
}) {
  const isMapped = Boolean(selectedCol && selectedCol !== UNMAPPED_SENTINEL);
  const isRequiredMissing = Boolean(def.required && !isMapped);
  // SPEC §1.3 #3: backend keys `confidence` by CSV column name, NOT role name.
  const rawConf = isMapped && selectedCol ? confidence[selectedCol] : undefined;
  const confScore = typeof rawConf === 'number' && Number.isFinite(rawConf) ? rawConf : undefined;
  const confMeta = confScore !== undefined ? getConfidenceMeta(confScore) : null;
  const selectValue = isMapped && selectedCol ? selectedCol : UNMAPPED_SENTINEL;

  return (
    <div
      className={`grid grid-cols-1 gap-3 rounded-lg border px-3.5 py-3 transition-colors md:grid-cols-12 md:items-center ${
        isRequiredMissing
          ? 'border-[var(--danger)]/40 bg-[var(--danger-soft)]/50'
          : 'border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60'
      }`}
    >
      <div className="md:col-span-5 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-medium text-[var(--text-primary)]">{def.label}</span>
          <code className="rounded bg-[var(--bg-elevated)] px-1.5 py-0.5 text-[11px] text-[var(--text-secondary)]">
            {def.role}
          </code>
          {def.required && (
            <Badge variant={isRequiredMissing ? 'danger' : 'info'} className="px-1.5 py-0 text-[10px]">
              {isRequiredMissing ? '必填缺失' : '必填'}
            </Badge>
          )}
        </div>
        <p className="text-xs text-[var(--text-muted)]">{def.hint}</p>
      </div>

      <div className="md:col-span-4">
        <Select
          value={selectValue}
          onValueChange={(val) => onChange(def.role, val === UNMAPPED_SENTINEL ? null : val)}
        >
          <SelectTrigger aria-label={`${def.label} (${def.role})`}>
            <SelectValue placeholder="不映射" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={UNMAPPED_SENTINEL}>不映射</SelectItem>
            {columns.map((col) => (
              <SelectItem key={col} value={col}>
                {col}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      <div className="md:col-span-3 flex flex-wrap items-center justify-start gap-1.5 md:justify-end">
        {isMapped ? (
          <>
            {confMeta && confScore !== undefined ? (
              <Badge variant={confMeta.variant} className="tabular-nums">
                {confMeta.label} {Math.round(confScore * 100)}%
              </Badge>
            ) : (
              <Badge variant="outline">已手动映射</Badge>
            )}
            {duplicateCount > 1 && (
              <Badge variant="warning" title="该原始列同时映射到了多个标准角色">
                复用列
              </Badge>
            )}
          </>
        ) : isRequiredMissing ? (
          <span className="inline-flex items-center gap-1 text-xs font-medium text-[var(--danger)]">
            <AlertCircle className="h-3.5 w-3.5" />
            必须指定来源列
          </span>
        ) : (
          <span className="text-xs text-[var(--text-muted)]">未映射</span>
        )}
      </div>
    </div>
  );
}

export function MappingTable({
  columns,
  mapping,
  confidence,
  onChange,
  onResetAuto,
}: MappingTableProps) {
  const [extendedOpen, setExtendedOpen] = React.useState(false);

  const validColumns = React.useMemo(
    () => columns.filter((c) => typeof c === 'string' && c.length > 0),
    [columns]
  );

  const missingRequiredRoles = React.useMemo(
    () =>
      REQUIRED_COLUMN_ROLES.filter((role) => {
        const val = mapping[role];
        return !val || val === UNMAPPED_SENTINEL;
      }),
    [mapping]
  );

  const isReturnedMapped = Boolean(
    mapping.returned && mapping.returned !== UNMAPPED_SENTINEL
  );

  // Track duplicate CSV column assignments for informative non-blocking badge
  const columnUsageCounts = React.useMemo(() => {
    const counts = new Map<string, number>();
    for (const val of Object.values(mapping)) {
      if (!val || val === UNMAPPED_SENTINEL) continue;
      counts.set(val, (counts.get(val) ?? 0) + 1);
    }
    return counts;
  }, [mapping]);

  const countGroupMapped = (group: ColumnRoleGroup) =>
    group.roles.filter((r) => {
      const val = mapping[r.role];
      return Boolean(val && val !== UNMAPPED_SENTINEL);
    }).length;

  const totalMappedCount = React.useMemo(
    () =>
      COLUMN_ROLE_GROUPS.reduce((sum, g) => sum + countGroupMapped(g), 0),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [mapping]
  );

  const renderGroupRoles = (group: ColumnRoleGroup) => (
    <div className="space-y-2.5">
      {group.roles.map((def) => {
        const raw = mapping[def.role];
        const selectedCol = raw && raw !== UNMAPPED_SENTINEL ? raw : null;
        const dup = selectedCol ? columnUsageCounts.get(selectedCol) ?? 0 : 0;
        return (
          <RoleMappingRow
            key={def.role}
            def={def}
            columns={validColumns}
            selectedCol={selectedCol}
            confidence={confidence}
            onChange={onChange}
            duplicateCount={dup}
          />
        );
      })}
    </div>
  );

  const requiredGroup = COLUMN_ROLE_GROUPS.find((g) => g.key === 'required');
  const commonGroup = COLUMN_ROLE_GROUPS.find((g) => g.key === 'common');
  const extendedGroup = COLUMN_ROLE_GROUPS.find((g) => g.key === 'extended');

  return (
    <Card>
      <CardHeader className="pb-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <CardTitle>标准电商字段映射</CardTitle>
            <CardDescription className="mt-1">
              系统已根据列名模式自动匹配标准角色；请核对必填字段并按需调整映射关系。
            </CardDescription>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="neutral" className="tabular-nums">
              已映射 {totalMappedCount} 项
            </Badge>
            {onResetAuto && (
              <Button type="button" variant="outline" size="sm" onClick={onResetAuto}>
                <RotateCcw className="h-3.5 w-3.5" />
                恢复自动识别
              </Button>
            )}
          </div>
        </div>

        {missingRequiredRoles.length > 0 ? (
          <div
            role="alert"
            className="mt-3 flex items-start gap-2.5 rounded-lg border border-[var(--danger)]/35 bg-[var(--danger-soft)] px-3.5 py-2.5 text-xs text-[var(--danger)]"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <div>
              <span className="font-semibold">缺少必填核心字段：</span>
              必须映射{' '}
              {missingRequiredRoles
                .map((r) => (r === 'order_date' ? '下单日期 (order_date)' : '销售额 (total_amount)'))
                .join('、')}
              ，才可继续下一步构建宽表。
            </div>
          </div>
        ) : (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-[var(--success)]/30 bg-[var(--success-soft)] px-3.5 py-2 text-xs text-[var(--success)]">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>必填核心字段（下单日期、销售额）均已就绪，可以继续下一步。</span>
          </div>
        )}

        {!isReturnedMapped && (
          <div className="mt-2 flex items-start gap-2.5 rounded-lg border border-[var(--warning)]/35 bg-[var(--warning-soft)] px-3.5 py-2.5 text-xs text-[var(--warning)]">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <div>
              <span className="font-semibold">提示：</span>
              尚未映射「是否退货 (returned)」字段。您仍可正常导入与查看核心销售看板，但退货率诊断与退货预测模型将自动降级为空态提示。
            </div>
          </div>
        )}
      </CardHeader>

      <CardContent className="space-y-6">
        {requiredGroup && (
          <section className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h4 className="text-sm font-semibold text-[var(--text-primary)]">
                  {requiredGroup.title}
                </h4>
                <p className="text-xs text-[var(--text-muted)]">{requiredGroup.description}</p>
              </div>
              <Badge
                variant={missingRequiredRoles.length === 0 ? 'success' : 'danger'}
                className="tabular-nums"
              >
                {countGroupMapped(requiredGroup)} / {requiredGroup.roles.length}
              </Badge>
            </div>
            {renderGroupRoles(requiredGroup)}
          </section>
        )}

        {commonGroup && (
          <section className="space-y-3 border-t border-[var(--border-subtle)] pt-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h4 className="text-sm font-semibold text-[var(--text-primary)]">
                  {commonGroup.title}
                </h4>
                <p className="text-xs text-[var(--text-muted)]">{commonGroup.description}</p>
              </div>
              <Badge variant="neutral" className="tabular-nums">
                {countGroupMapped(commonGroup)} / {commonGroup.roles.length}
              </Badge>
            </div>
            {renderGroupRoles(commonGroup)}
          </section>
        )}

        {extendedGroup && (
          <section className="border-t border-[var(--border-subtle)] pt-5">
            <Collapsible open={extendedOpen} onOpenChange={setExtendedOpen}>
              <CollapsibleTrigger asChild>
                <button
                  type="button"
                  className="flex w-full cursor-pointer items-center justify-between rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)]/50 px-4 py-3 text-left transition-colors hover:bg-[var(--bg-elevated)]"
                >
                  <div className="flex items-center gap-2.5">
                    {extendedOpen ? (
                      <ChevronDown className="h-4 w-4 text-[var(--text-muted)]" />
                    ) : (
                      <ChevronRight className="h-4 w-4 text-[var(--text-muted)]" />
                    )}
                    <div>
                      <div className="text-sm font-semibold text-[var(--text-primary)]">
                        {extendedGroup.title}
                      </div>
                      <div className="text-xs text-[var(--text-muted)]">
                        {extendedGroup.description}
                      </div>
                    </div>
                  </div>
                  <Badge variant="neutral" className="shrink-0 tabular-nums">
                    已映射 {countGroupMapped(extendedGroup)} / {extendedGroup.roles.length}
                  </Badge>
                </button>
              </CollapsibleTrigger>
              <CollapsibleContent className="pt-3">
                {renderGroupRoles(extendedGroup)}
              </CollapsibleContent>
            </Collapsible>
          </section>
        )}
      </CardContent>
    </Card>
  );
}

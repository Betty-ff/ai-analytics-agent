import * as React from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Check,
  CheckCircle2,
  FileSpreadsheet,
  Loader2,
  RefreshCw,
  Rocket,
  UploadCloud,
} from 'lucide-react';
import { toast } from 'sonner';
import {
  ApiError,
  datasetsApi,
  queryKeys,
  type CsvPreviewResponse,
  type JobItem,
} from '@/api';
import { ErrorBanner, PageHeader } from '@/components/feedback';
import {
  Badge,
  Button,
  buttonVariants,
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
  Input,
} from '@/components/ui';
import { ALL_COLUMN_ROLES, REQUIRED_COLUMN_ROLES, ROLE_LABEL_MAP } from '@/lib/columnRoles';
import { formatFileSizeMb, formatNumber, formatPercent } from '@/lib/format';
import { MappingTable, UNMAPPED_SENTINEL } from './MappingTable';
import { SamplePreviewTable } from './SamplePreviewTable';

type WizardStep = 1 | 2 | 3;

const STEP_ITEMS: Array<{ step: WizardStep; title: string; subtitle: string }> = [
  { step: 1, title: '上传与预览', subtitle: '解析编码与数据质量' },
  { step: 2, title: '字段映射校验', subtitle: '核对必填与扩展角色' },
  { step: 3, title: '确认与异步建模', subtitle: '提交 ETL 与 AutoML' },
];

function buildInitialMapping(preview: CsvPreviewResponse): Record<string, string | null> {
  const columnSet = new Set(preview.columns);
  const next: Record<string, string | null> = {};
  for (const roleDef of ALL_COLUMN_ROLES) {
    next[roleDef.role] = null;
  }
  for (const [role, col] of Object.entries(preview.mapping || {})) {
    if (typeof col === 'string' && col.trim() !== '' && columnSet.has(col)) {
      next[role] = col;
    } else if (!(role in next)) {
      next[role] = null;
    }
  }
  return next;
}

export function DatasetImportPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const fileInputRef = React.useRef<HTMLInputElement | null>(null);

  const [step, setStep] = React.useState<WizardStep>(1);
  const [selectedFile, setSelectedFile] = React.useState<File | null>(null);
  const [isDragging, setIsDragging] = React.useState(false);
  const [preview, setPreview] = React.useState<CsvPreviewResponse | null>(null);
  const [effectiveMapping, setEffectiveMapping] = React.useState<Record<string, string | null>>({});
  const [previewError, setPreviewError] = React.useState<{
    title: string;
    message: string;
  } | null>(null);

  const [timeBudgetInput, setTimeBudgetInput] = React.useState('');
  const [submitError, setSubmitError] = React.useState<string | null>(null);
  const [submittedResult, setSubmittedResult] = React.useState<{
    job?: JobItem;
    datasetName?: string;
  } | null>(null);

  const previewMutation = useMutation({
    mutationFn: (file: File) => datasetsApi.previewCsv(file),
    onSuccess: (data, file) => {
      setPreview(data);
      setEffectiveMapping(buildInitialMapping(data));
      setPreviewError(null);
      setSubmittedResult(null);
      toast.success(`已完成「${data.filename || file.name}」结构预览`);
    },
    onError: (err) => {
      setPreview(null);
      setEffectiveMapping({});
      if (err instanceof ApiError && err.status === 413) {
        setPreviewError({
          title: '文件体积超出限制（HTTP 413）',
          message: err.detail || '上传文件超过服务端允许的最大体积上限，请拆分或压缩后重试。',
        });
      } else {
        setPreviewError({
          title: 'CSV 预览解析失败',
          message:
            err instanceof ApiError
              ? err.detail
              : '无法解析该文件，请确认文件为标准 CSV 格式且首行包含列名。',
        });
      }
    },
  });

  const parsedTimeBudget = React.useMemo(() => {
    const trimmed = timeBudgetInput.trim();
    if (!trimmed) return { valid: true, value: undefined as number | undefined };
    const num = Number(trimmed);
    if (!Number.isInteger(num) || num < 5 || num > 3600) {
      return { valid: false, value: undefined as number | undefined };
    }
    return { valid: true, value: num };
  }, [timeBudgetInput]);

  const uploadMutation = useMutation({
    mutationFn: async () => {
      if (!selectedFile) {
        throw new Error('请先选择需要导入的 CSV 文件');
      }
      if (!parsedTimeBudget.valid) {
        throw new Error('AutoML 时间预算需为 5 到 3600 之间的整数秒');
      }
      const overrides: Record<string, string> = {};
      for (const [role, col] of Object.entries(effectiveMapping)) {
        if (typeof col === 'string' && col.trim() !== '' && col !== UNMAPPED_SENTINEL) {
          overrides[role] = col;
        }
      }
      return datasetsApi.uploadCsv(selectedFile, overrides, {
        asyncMode: true,
        timeBudget: parsedTimeBudget.value,
      });
    },
    onSuccess: async (res) => {
      setSubmitError(null);
      if (res.job) {
        const createdJob = res.job;
        queryClient.setQueryData<JobItem[]>(queryKeys.jobs.all, (prev = []) => [
          createdJob,
          ...prev.filter((item) => item.id !== createdJob.id),
        ]);
      }
      await queryClient.invalidateQueries({ queryKey: queryKeys.jobs.all });
      if (!res.job && res.dataset) {
        await queryClient.invalidateQueries({ queryKey: queryKeys.datasets.all });
      }
      setSubmittedResult({
        job: res.job,
        datasetName: selectedFile?.name,
      });
      toast.success('异步数据导入任务已提交，后台正在构建宽表与模型');
    },
    onError: (err) => {
      const msg =
        err instanceof ApiError
          ? err.status === 413
            ? `文件体积超出限制（HTTP 413）：${err.detail}`
            : err.detail
          : err instanceof Error
            ? err.message
            : '提交导入任务失败，请稍后重试';
      setSubmitError(msg);
      toast.error(msg);
    },
  });

  const handleSelectFile = (file: File | null | undefined) => {
    if (!file) return;
    if (!file.name.toLowerCase().endsWith('.csv')) {
      setPreviewError({
        title: '文件格式不受支持',
        message: `仅支持 .csv 格式文件，当前选择的文件为「${file.name}」。`,
      });
      return;
    }
    setSelectedFile(file);
    setPreview(null);
    setPreviewError(null);
    setSubmitError(null);
    setSubmittedResult(null);
    setStep(1);
    previewMutation.mutate(file);
  };

  const handleResetUpload = () => {
    setSelectedFile(null);
    setPreview(null);
    setEffectiveMapping({});
    setPreviewError(null);
    setSubmitError(null);
    setSubmittedResult(null);
    setTimeBudgetInput('');
    setStep(1);
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  const handleMappingChange = (role: string, csvColumn: string | null) => {
    setEffectiveMapping((prev) => ({
      ...prev,
      [role]: csvColumn,
    }));
  };

  const handleResetAutoMapping = () => {
    if (!preview) return;
    setEffectiveMapping(buildInitialMapping(preview));
    toast.success('已恢复自动识别的字段映射');
  };

  // Validate required roles via effectiveMapping directly (SPEC §1.3 #3)
  const hasRequiredRoles = REQUIRED_COLUMN_ROLES.every((role) => {
    const val = effectiveMapping[role];
    return typeof val === 'string' && val.trim() !== '' && val !== UNMAPPED_SENTINEL;
  });

  const isReturnedMapped = Boolean(
    effectiveMapping.returned && effectiveMapping.returned !== UNMAPPED_SENTINEL
  );

  const mappedEntries = React.useMemo(
    () =>
      Object.entries(effectiveMapping).filter(
        (entry): entry is [string, string] =>
          typeof entry[1] === 'string' &&
          entry[1].trim() !== '' &&
          entry[1] !== UNMAPPED_SENTINEL
      ),
    [effectiveMapping]
  );

  const fileSizeMb = selectedFile ? selectedFile.size / (1024 * 1024) : 0;

  return (
    <div className="space-y-6">
      <PageHeader
        title="CSV 数据导入向导"
        description="三步完成上传预览、标准电商字段映射校验与异步 AutoML 建模"
        actions={
          <Button variant="outline" onClick={() => navigate('/datasets')}>
            <ArrowLeft className="h-4 w-4" />
            返回数据集列表
          </Button>
        }
      />

      {/* Stepper */}
      <nav aria-label="导入步骤" className="grid gap-3 sm:grid-cols-3">
        {STEP_ITEMS.map((item) => {
          const isCurrent = step === item.step;
          const isDone = step > item.step || Boolean(submittedResult && item.step === 3);
          return (
            <div
              key={item.step}
              className={`flex items-center gap-3 rounded-xl border px-4 py-3 transition-colors ${
                isCurrent
                  ? 'border-[var(--accent)] bg-[var(--accent-soft)]/50'
                  : isDone
                    ? 'border-[var(--success)]/35 bg-[var(--success-soft)]/40'
                    : 'border-[var(--border-subtle)] bg-[var(--bg-surface)]'
              }`}
            >
              <div
                className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-xs font-semibold tabular-nums ${
                  isCurrent
                    ? 'bg-[var(--accent)] text-[var(--accent-foreground)]'
                    : isDone
                      ? 'bg-[var(--success)] text-white'
                      : 'bg-[var(--bg-elevated)] text-[var(--text-muted)]'
                }`}
              >
                {isDone && !isCurrent ? <Check className="h-3.5 w-3.5" /> : item.step}
              </div>
              <div className="min-w-0">
                <div className="truncate text-sm font-semibold text-[var(--text-primary)]">
                  {item.title}
                </div>
                <div className="truncate text-xs text-[var(--text-muted)]">{item.subtitle}</div>
              </div>
            </div>
          );
        })}
      </nav>

      {/* Step 1: Upload & Preview */}
      {step === 1 && (
        <div className="space-y-5">
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <CardTitle>第 1 步：上传 CSV 文件并预览</CardTitle>
                  <CardDescription className="mt-1">
                    支持 UTF-8 / GB18030 / GBK 等常见编码自动探测，单文件上限受服务端配置约束。
                  </CardDescription>
                </div>
                {(selectedFile || previewError) && (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={handleResetUpload}
                    disabled={previewMutation.isPending}
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                    重新上传
                  </Button>
                )}
              </div>
            </CardHeader>
            <CardContent className="space-y-4">
              <input
                ref={fileInputRef}
                type="file"
                accept=".csv,text/csv"
                className="hidden"
                onChange={(e) => handleSelectFile(e.target.files?.[0])}
              />

              <div
                role="button"
                tabIndex={0}
                onClick={() => fileInputRef.current?.click()}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    fileInputRef.current?.click();
                  }
                }}
                onDragOver={(e) => {
                  e.preventDefault();
                  setIsDragging(true);
                }}
                onDragLeave={() => setIsDragging(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setIsDragging(false);
                  handleSelectFile(e.dataTransfer.files?.[0]);
                }}
                className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-10 text-center transition-colors ${
                  isDragging
                    ? 'border-[var(--accent)] bg-[var(--accent-soft)]'
                    : 'border-[var(--border-strong)] bg-[var(--bg-canvas)]/70 hover:border-[var(--accent)]/60 hover:bg-[var(--bg-elevated)]/40'
                }`}
              >
                <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-[var(--accent-soft)] text-[var(--accent)]">
                  {previewMutation.isPending ? (
                    <Loader2 className="h-5 w-5 animate-spin" />
                  ) : (
                    <UploadCloud className="h-5 w-5" />
                  )}
                </div>
                <div className="text-sm font-semibold text-[var(--text-primary)]">
                  {previewMutation.isPending
                    ? '正在流式上传并探测编码与列名...'
                    : selectedFile
                      ? `已选择文件：${selectedFile.name}`
                      : '点击选择或拖拽 CSV 文件到此区域'}
                </div>
                <p className="mt-1 text-xs text-[var(--text-muted)] tabular-nums">
                  {selectedFile
                    ? `文件大小 ${formatFileSizeMb(fileSizeMb)} · 点击可更换其他 CSV 文件`
                    : '建议首行为英文字段名或规范中文表头（如 order_date、total_amount）'}
                </p>
              </div>

              {previewError && (
                <ErrorBanner
                  title={previewError.title}
                  message={previewError.message}
                  onRetry={selectedFile ? () => previewMutation.mutate(selectedFile) : undefined}
                />
              )}

              {preview && (
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3.5">
                    <div className="text-xs text-[var(--text-muted)]">探测编码</div>
                    <div className="mt-1 font-mono text-base font-semibold text-[var(--text-primary)]">
                      {preview.encoding}
                    </div>
                  </div>
                  <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3.5">
                    <div className="text-xs text-[var(--text-muted)]">总数据行数</div>
                    <div className="mt-1 text-base font-semibold text-[var(--text-primary)] tabular-nums">
                      {formatNumber(preview.total_rows)} 行
                    </div>
                  </div>
                  <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3.5">
                    <div className="text-xs text-[var(--text-muted)]">原始列数</div>
                    <div className="mt-1 text-base font-semibold text-[var(--text-primary)] tabular-nums">
                      {formatNumber(preview.column_count)} 列
                    </div>
                  </div>
                  <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3.5">
                    <div className="text-xs text-[var(--text-muted)]">样本缺失率</div>
                    <div className="mt-1 text-base font-semibold text-[var(--text-primary)] tabular-nums">
                      {formatPercent(preview.null_ratio, 1)}
                    </div>
                  </div>
                </div>
              )}
            </CardContent>
            <CardFooter className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-4">
              <span className="text-xs text-[var(--text-muted)]">
                {preview
                  ? '结构探测完成，点击下一步确认字段角色映射。'
                  : '上传 CSV 后自动生成文件质量统计与样本预览。'}
              </span>
              <Button
                type="button"
                disabled={!preview || previewMutation.isPending}
                onClick={() => setStep(2)}
              >
                下一步：配置字段映射
                <ArrowRight className="h-4 w-4" />
              </Button>
            </CardFooter>
          </Card>

          {preview && (
            <SamplePreviewTable
              columns={preview.columns}
              rows={preview.sample_rows}
              mapping={effectiveMapping}
            />
          )}
        </div>
      )}

      {/* Step 2: Sample Preview + Mapping Table */}
      {step === 2 && preview && (
        <div className="space-y-5">
          <SamplePreviewTable
            columns={preview.columns}
            rows={preview.sample_rows}
            mapping={effectiveMapping}
          />

          <MappingTable
            columns={preview.columns}
            mapping={effectiveMapping}
            confidence={preview.confidence || {}}
            onChange={handleMappingChange}
            onResetAuto={handleResetAutoMapping}
          />

          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-5 py-4">
            <Button type="button" variant="outline" onClick={() => setStep(1)}>
              <ArrowLeft className="h-4 w-4" />
              上一步
            </Button>
            <div className="flex flex-wrap items-center gap-3">
              {!hasRequiredRoles && (
                <span className="text-xs font-medium text-[var(--danger)]">
                  请先完成「下单日期」与「销售额」必填映射
                </span>
              )}
              <Button type="button" disabled={!hasRequiredRoles} onClick={() => setStep(3)}>
                下一步：确认导入
                <ArrowRight className="h-4 w-4" />
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Step 3: Confirmation Summary & Async Submit */}
      {step === 3 && preview && (
        <div className="space-y-5">
          {submittedResult ? (
            <Card className="border-[var(--success)]/40">
              <CardHeader>
                <div className="flex items-start gap-3">
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[var(--success-soft)] text-[var(--success)]">
                    <CheckCircle2 className="h-5 w-5" />
                  </div>
                  <div className="space-y-1">
                    <CardTitle>数据导入任务已进入后台队列</CardTitle>
                    <CardDescription>
                      数据清洗、RFM 分群、AutoML 训练与宽表构建正在异步执行，完成后右上角任务托盘将弹出快捷直达提醒。
                    </CardDescription>
                  </div>
                </div>
              </CardHeader>
              <CardContent className="space-y-4">
                <dl className="grid gap-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-4 text-xs sm:grid-cols-3">
                  <div>
                    <dt className="text-[var(--text-muted)]">任务编号</dt>
                    <dd className="mt-1 font-mono text-sm font-semibold text-[var(--text-primary)] tabular-nums">
                      {submittedResult.job ? `#${submittedResult.job.id.slice(0, 8)}` : '已同步完成'}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[var(--text-muted)]">文件名</dt>
                    <dd className="mt-1 truncate text-sm font-medium text-[var(--text-primary)]">
                      {submittedResult.datasetName || preview.filename}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[var(--text-muted)]">任务状态</dt>
                    <dd className="mt-1">
                      <Badge variant="info">
                        {submittedResult.job?.status === 'running'
                          ? '运行中'
                          : submittedResult.job?.status === 'succeeded'
                            ? '已完成'
                            : '排队中'}
                      </Badge>
                    </dd>
                  </div>
                </dl>
              </CardContent>
              <CardFooter className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-4">
                <Button type="button" variant="outline" onClick={handleResetUpload}>
                  <FileSpreadsheet className="h-4 w-4" />
                  继续导入其他文件
                </Button>
                <div className="flex flex-wrap items-center gap-2">
                  <Link to="/datasets" className={buttonVariants({ variant: 'outline' })}>
                    返回数据集列表
                  </Link>
                  <Link to="/jobs" className={buttonVariants({ variant: 'default' })}>
                    <Activity className="h-4 w-4" />
                    查看任务中心
                  </Link>
                </div>
              </CardFooter>
            </Card>
          ) : (
            <Card>
              <CardHeader>
                <CardTitle>第 3 步：确认导入参数并提交异步建模</CardTitle>
                <CardDescription>
                  确认文件信息、字段映射与可选 AutoML 训练时间预算后，任务将在后台沙箱中异步执行。
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-5">
                {submitError && (
                  <ErrorBanner title="提交导入任务失败" message={submitError} />
                )}

                <dl className="grid gap-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-4 text-xs sm:grid-cols-2 lg:grid-cols-4">
                  <div>
                    <dt className="text-[var(--text-muted)]">待导入文件</dt>
                    <dd className="mt-1 truncate text-sm font-semibold text-[var(--text-primary)]">
                      {selectedFile?.name || preview.filename}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[var(--text-muted)]">文件大小 / 编码</dt>
                    <dd className="mt-1 text-sm font-medium text-[var(--text-primary)] tabular-nums">
                      {formatFileSizeMb(fileSizeMb)} · {preview.encoding}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[var(--text-muted)]">数据规模</dt>
                    <dd className="mt-1 text-sm font-medium text-[var(--text-primary)] tabular-nums">
                      {formatNumber(preview.total_rows)} 行 × {formatNumber(preview.column_count)} 列
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[var(--text-muted)]">已映射标准字段</dt>
                    <dd className="mt-1 text-sm font-semibold text-[var(--accent)] tabular-nums">
                      {mappedEntries.length} 项
                    </dd>
                  </div>
                </dl>

                {!isReturnedMapped && (
                  <div className="flex items-start gap-2.5 rounded-lg border border-[var(--warning)]/35 bg-[var(--warning-soft)] px-3.5 py-2.5 text-xs text-[var(--warning)]">
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                    <div>
                      当前未映射「是否退货 (returned)」字段，导入成功后退货率诊断与退货预测功能将自动降级提示。
                    </div>
                  </div>
                )}

                <div className="space-y-2">
                  <div className="text-xs font-semibold text-[var(--text-secondary)]">
                    已确认的映射明细
                  </div>
                  <div className="flex flex-wrap gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 p-3">
                    {mappedEntries.map(([role, col]) => {
                      const isReq = (REQUIRED_COLUMN_ROLES as readonly string[]).includes(role);
                      return (
                        <Badge
                          key={role}
                          variant={isReq ? 'info' : 'neutral'}
                          className="gap-1.5 py-1 text-xs"
                        >
                          <span>{ROLE_LABEL_MAP[role] || role}</span>
                          <span className="opacity-60">←</span>
                          <span className="font-mono">{col}</span>
                        </Badge>
                      );
                    })}
                  </div>
                </div>

                <div className="max-w-sm space-y-1.5">
                  <label
                    htmlFor="automl-time-budget"
                    className="block text-xs font-semibold text-[var(--text-secondary)]"
                  >
                    AutoML 训练时间预算（秒，可选）
                  </label>
                  <Input
                    id="automl-time-budget"
                    type="number"
                    min={5}
                    max={3600}
                    step={1}
                    placeholder="留空则使用系统默认预算"
                    value={timeBudgetInput}
                    onChange={(e) => setTimeBudgetInput(e.target.value)}
                    className="tabular-nums"
                  />
                  {!parsedTimeBudget.valid ? (
                    <p className="text-xs text-[var(--danger)]">
                      请输入 5 至 3600 之间的整数秒，或留空使用默认配置。
                    </p>
                  ) : (
                    <p className="text-xs text-[var(--text-muted)]">
                      用于控制自动特征工程与分类/回归模型训练时长；留空即可快速完成。
                    </p>
                  )}
                </div>
              </CardContent>
              <CardFooter className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-4">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setStep(2)}
                  disabled={uploadMutation.isPending}
                >
                  <ArrowLeft className="h-4 w-4" />
                  上一步：调整映射
                </Button>
                <Button
                  type="button"
                  disabled={
                    uploadMutation.isPending || !hasRequiredRoles || !parsedTimeBudget.valid
                  }
                  onClick={() => uploadMutation.mutate()}
                >
                  {uploadMutation.isPending ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      正在提交任务...
                    </>
                  ) : (
                    <>
                      <Rocket className="h-4 w-4" />
                      开始异步导入与建模
                    </>
                  )}
                </Button>
              </CardFooter>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}

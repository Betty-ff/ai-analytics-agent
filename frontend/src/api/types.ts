export type SchemaPack = 'builtin' | 'olist' | 'custom' | string;
export type UserRole = 'admin' | 'member';

// ── Auth & Account ───────────────────────────────────────────
export interface UserProfile {
  user_id: string;
  username: string;
  display_name: string;
  email: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
  last_login_at: string;
}

export interface AuthResponse {
  token: string;
  user_id: string;
  username: string;
  display_name?: string;
  workspace_id: string;
  role: UserRole;
  default_dataset_id: string;
}

export interface AuthMeResponse {
  user: UserProfile;
  workspace_id: string;
  default_dataset_id: string;
}

export interface WorkspaceUsage {
  dataset_count: number;
  conversation_count: number;
  conversation_limit: number;
  report_count: number;
  storage_mb: number;
}

export interface AuditLogEntry {
  action: string;
  detail: string;
  time: string;
}

export interface AdminUserItem {
  user_id: string;
  username: string;
  display_name: string;
  email: string;
  role: UserRole;
  is_active: boolean;
  last_login_at: string;
}

// ── Datasets ─────────────────────────────────────────────────
export type DatasetStatus = 'ready' | 'processing' | 'failed' | string;

export interface DatasetItem {
  id: string;
  name: string;
  schema_pack: SchemaPack;
  row_count: number;
  status: DatasetStatus;
  version_hash: string;
  created_at?: string;
  db_path?: string;
  artifacts_dir?: string;
}

export interface CsvPreviewResponse {
  filename: string;
  encoding: string;
  total_rows: number;
  columns: string[];
  column_count: number;
  null_ratio: number;
  mapping: Record<string, string>;
  confidence: Record<string, number>;
  missing_required: string[];
  sample_rows: Array<Record<string, unknown>>;
}

// ── Overview & OLAP ──────────────────────────────────────────
export type TimeGrain = 'day' | 'week' | 'month' | 'quarter';

export interface DashboardKpi {
  slot: string;
  label: string;
  value: string;
  note: string;
}

export interface DashboardCharts {
  trend?: Record<string, unknown> | null;
  pie?: Record<string, unknown> | null;
  region?: Record<string, unknown> | null;
  rfm?: Record<string, unknown> | null;
  return?: Record<string, unknown> | null;
  profit?: Record<string, unknown> | null;
  [key: string]: Record<string, unknown> | null | undefined;
}

export interface DashboardPayload {
  status?: string;
  subtitle?: string;
  footnote?: string;
  kpis?: DashboardKpi[];
  charts?: DashboardCharts;
  dataset?: {
    id: string;
    name: string;
    schema_pack: SchemaPack;
    row_count: number;
  };
}

export interface OverviewFilterOptions {
  dataset_id: string;
  schema_pack: SchemaPack;
  date_min?: string | null;
  date_max?: string | null;
  categories?: string[];
  regions?: string[];
  channels?: string[];
}

export interface OlapSceneQuery {
  dataset_id?: string;
  date_from?: string | null;
  date_to?: string | null;
  time_grain?: TimeGrain;
  channel?: string | null;
  region?: string | null;
  category?: string | null;
}

export interface OlapScenesResponse {
  dataset_id: string;
  schema_pack: SchemaPack;
  time_grain: TimeGrain;
  summary: {
    total_gmv: number;
    total_orders: number;
    aov: number;
  };
  trend: Array<[string, number, number]>;
  by_channel: Array<unknown[]>;
  by_city: Array<unknown[]>;
  by_category: Array<unknown[]>;
  drill_products: Array<unknown[]>;
  by_rfm: Array<[string, number, number, number]>;
  by_acq_channel: Array<unknown[]>;
  by_cat_return: Array<unknown[]>;
  by_return_reason: Array<unknown[]>;
}

// ── Chat & Conversations ─────────────────────────────────────
export type RouteLayer =
  | 'verified_query'
  | 'metric_layer'
  | 'semantic_layer'
  | 'text_to_sql'
  | 'diagnosis'
  | 'rag'
  | 'rag_insufficient'
  | 'ml_tool'
  | 'direct_llm';

export interface RouteDetail {
  router_source?: string | null;
  metric_id?: string | null;
  metric_name?: string | null;
  verified_query_id?: string | null;
  verified_query_title?: string | null;
  verified_query_confidence?: number | null;
  verified_query_match_type?: string | null;
  tools_used?: string[];
}

export interface ToolTraceEntry {
  tool?: string;
  sql?: string;
  preview?: string;
  source?: string | null;
  metric_id?: string | null;
  metric_name?: string | null;
  verified_query_id?: string | null;
  verified_query_title?: string | null;
  confidence?: number | null;
  match_type?: string | null;
  status?: string | null;
}

export interface ConversationItem {
  id: string;
  title: string;
  dataset_id: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface ChatMessage {
  id?: string;
  role: 'user' | 'assistant';
  content: string;
  sql_used?: string | null;
  tool_trace?: ToolTraceEntry[];
  route_layer?: RouteLayer;
  route_detail?: RouteDetail | null;
  router_source?: string | null;
  short_circuited?: boolean;
  created_at?: string;
}

export interface ChatAskResponse {
  conversation_id: string;
  dataset_id: string;
  message_id?: string | null;
  answer: string;
  sql_used?: string | null;
  tool_trace: ToolTraceEntry[];
  short_circuited: boolean;
  route_layer?: RouteLayer;
  route_detail?: RouteDetail | null;
  router_source?: string | null;
}

// ── Chat Feedback & Admin Badcase Loop ───────────────────────
export type FeedbackRating = 'up' | 'down';
export type FeedbackStatus = 'pending' | 'resolved';

export interface MessageFeedbackItem {
  id: string;
  workspace_id: string;
  user_id: string;
  conversation_id: string;
  message_id: string;
  dataset_id?: string | null;
  schema_pack: string;
  question_text: string;
  answer_excerpt?: string | null;
  original_sql?: string | null;
  route_layer?: RouteLayer | null;
  rating: FeedbackRating;
  reason?: string | null;
  expected_note?: string | null;
  status: FeedbackStatus;
  corrected_sql?: string | null;
  verified_query_id?: string | null;
  resolved_by?: string | null;
  resolved_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface AdminFeedbackItem extends MessageFeedbackItem {
  username?: string;
  workspace_name?: string;
  dataset_name?: string | null;
}

export interface SubmitFeedbackPayload {
  rating: FeedbackRating;
  reason?: string;
  expected_note?: string;
}

export interface ResolveFeedbackPayload {
  corrected_sql?: string;
  promote_to_verified: boolean;
  title?: string;
  question_pattern?: string;
  aliases?: string[];
  description?: string;
  bind_to_dataset?: boolean;
}

export type ChatStreamStageStep =
  | 'routing'
  | 'rag_search'
  | 'sql_query'
  | 'diagnosis'
  | 'ml_tool'
  | 'verifying'
  | 'generating';

export interface ChatStreamStageEvent {
  step: ChatStreamStageStep;
  label: string;
  detail?: string;
  tool?: string;
  source?: string;
}

export interface ChatStreamDeltaEvent {
  text: string;
}

export interface ChatStreamErrorEvent {
  code: string;
  message: string;
  recoverable?: boolean;
}

export interface ChatStreamCallbacks {
  onStage?: (event: ChatStreamStageEvent) => void;
  onDelta?: (event: ChatStreamDeltaEvent) => void;
  onDone?: (response: ChatAskResponse) => void;
  onError?: (event: ChatStreamErrorEvent) => void;
}

// ── Reports ──────────────────────────────────────────────────
export interface ReportSectionDef {
  key: string;
  title: string;
  description?: string;
  default?: boolean;
}

export interface ReportItem {
  id: string;
  dataset_id: string;
  created_at: string;
  use_llm: boolean;
  sections: string[];
  pdf_path?: string | null;
  md_path?: string | null;
  html_path?: string | null;
}

export interface GenerateReportPayload {
  dataset_id?: string;
  sections?: string[];
  use_llm: boolean;
  force_refresh: boolean;
  async_mode: boolean;
}

// ── Jobs ─────────────────────────────────────────────────────
export type JobStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'cancelled';

export interface JobItem {
  id: string;
  job_type: 'dataset_etl' | 'report_generate' | string;
  status: JobStatus;
  progress: number;
  result: Record<string, unknown> | null;
  error_msg: string;
  created_at: string;
  updated_at: string;
}

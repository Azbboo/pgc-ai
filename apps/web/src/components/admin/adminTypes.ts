import type {
  ApiAdminAnnouncementItem,
  ApiAdminCodeItem,
  ApiAdminOpsOverviewResponse,
  ApiCommandReceipt,
  ApiAdminOverviewResponse,
  ApiAdminSettingsResponse,
  ApiAdminUserDetailResponse,
  ApiAdminUserSummary,
} from "@pgc-ai/api-contract";
import type { StrategyEvolutionPayload } from "@/types/screener";

export interface AdminSessionRecord {
  session_id: string;
  ip_address: string;
  device_label: string;
  user_agent: string;
  last_seen_at: string | null;
  created_at: string | null;
  expires_at: string | null;
}

export interface AdminLoginEventRecord {
  event_id: string;
  user_id: string | null;
  username: string;
  outcome: string;
  failure_reason: string | null;
  ip_address: string;
  device_label: string;
  user_agent: string;
  created_at: string | null;
}

export interface AdminUsageSnapshot {
  ai_calls_hour_used?: number;
  ai_calls_day_used?: number;
  watchlist_used?: number;
  monitor_rules_used?: number;
  research_pool_month_used?: number;
  clips_month_used?: number;
}

export interface AdminQuotaOverrideRecord {
  override_id?: string;
  quota_key: string;
  value: number | boolean;
  expires_at?: string | null;
  reason?: string;
  operator_user_id?: string | null;
  created_at?: string | null;
}

export interface AdminMembershipLedgerRecord {
  ledger_id: string;
  user_id: string;
  username?: string | null;
  action: string;
  from_plan?: string | null;
  to_plan: string;
  delta_days?: number | null;
  expires_after?: string | null;
  source?: string | null;
  ref_code_id?: string | null;
  order_id?: string | null;
  payment_channel?: string | null;
  amount_cents?: number | null;
  operator_user_id?: string | null;
  operator_username?: string | null;
  note?: string;
  created_at?: string | null;
}

export interface AdminUserMembershipSnapshot {
  plan_code: string;
  plan_name: string;
  tier_rank: number;
  status: string;
  starts_at?: string | null;
  expires_at?: string | null;
  source?: string;
  is_expiring_soon?: boolean;
  is_admin_bypass?: boolean;
  quotas: Record<string, number>;
  features: Record<string, boolean>;
  overrides?: AdminQuotaOverrideRecord[];
  usage?: AdminUsageSnapshot;
  ledger?: AdminMembershipLedgerRecord[];
}

export interface AdminAuditLogRecord {
  log_id: string;
  category: string;
  action: string;
  actor_user_id?: string | null;
  actor_username?: string | null;
  target_user_id?: string | null;
  resource_type?: string | null;
  resource_id?: string | null;
  outcome: string;
  ip_address?: string | null;
  latency_ms?: number | null;
  detail_json?: string | null;
  before_json?: string | null;
  after_json?: string | null;
  created_at?: string | null;
}

export interface AdminUserDetailTyped
  extends Omit<
    ApiAdminUserDetailResponse,
    | "sessions"
    | "login_events"
    | "membership"
    | "quota_overrides"
    | "recent_audit_logs"
    | "membership_ledger"
  > {
  sessions: AdminSessionRecord[];
  login_events: AdminLoginEventRecord[];
  membership: AdminUserMembershipSnapshot;
  quota_overrides: AdminQuotaOverrideRecord[];
  recent_audit_logs: AdminAuditLogRecord[];
  membership_ledger: AdminMembershipLedgerRecord[];
}

export interface AdminBatchCodeCreatedItem extends ApiAdminCodeItem {
  code: string;
}

export interface AdminBatchCodeCreateTyped {
  batch_no: string;
  code_type: string;
  codes: string[];
  count: number;
  items: AdminBatchCodeCreatedItem[];
}

export interface AdminLedgerListTyped {
  items: AdminMembershipLedgerRecord[];
  ledger: AdminMembershipLedgerRecord[];
  limit: number;
  offset: number;
  total: number;
}

export interface AdminAuditLogsListTyped {
  items: AdminAuditLogRecord[];
  logs: AdminAuditLogRecord[];
  limit: number;
  offset: number;
  total: number;
}

export interface AdminMeozStatus {
  meoz_key_configured?: boolean;
  auth_mode?: string;
  circuit_open_401?: boolean;
  unauthorized_ops?: number;
  manifest_revision?: string;
  manifest_interface_count?: number;
  intraday_nodes?: number;
  history_node?: string;
}

export interface AdminSyncJobRecord {
  job_id: string;
  source_mode?: string;
  target_trade_date?: string | null;
  manifest_revision?: string | null;
  status: string;
  started_at?: string | null;
  finished_at?: string | null;
}

export interface AdminSystemHealth {
  meoz?: AdminMeozStatus;
  duckdb_path?: string;
  table_counts?: Record<string, number>;
  recent_jobs?: AdminSyncJobRecord[];
  redis_enabled?: boolean;
  oltp_backend?: string;
  latest_sync_job?: AdminSyncJobRecord | null;
}

export interface AdminOverviewTyped extends Omit<ApiAdminOverviewResponse, "system_health"> {
  system_health: AdminSystemHealth;
}

export interface AdminOpsOverviewTyped
  extends Omit<ApiAdminOpsOverviewResponse, "meoz" | "recent_jobs" | "settings"> {
  meoz: AdminMeozStatus;
  recent_jobs: AdminSyncJobRecord[];
  settings: ApiAdminSettingsResponse;
}

interface ManualResult {
  outcome?:ApiCommandReceipt["state"];
  outcome_note?:string;
  command_id?:string;
}

export interface AdminTriggerSyncResponse extends ManualResult {
  ok?: boolean;
  status?: string;
  job_id?: string;
  source?: string;
  count?: number;
  synced?: number | boolean;
  trade_date?: string | null;
  message?: string;
  warning?: string;
  mode?: string;
  reason?: string;
}

export interface AdminEvolutionMutationResponse extends ManualResult {
  rescan_state?:"failed"|"queued"|"done";
  queued?: boolean;
  queued_rescan?: boolean;
  warning?: string;
  ok?: boolean;
  action?: string;
  version_id?: string;
  message: string;
  evolution: StrategyEvolutionPayload;
}

export type AdminUserRow = ApiAdminUserSummary;
export type AdminAnnouncementRow = ApiAdminAnnouncementItem;

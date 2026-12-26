import type { ApiAgentPick } from "@pgc-ai/api-contract";

export type AgentStyleMode = "short_mainline" | "trend_leader" | "event_lurk";
export type AgentCapitalTier = "SMALL" | "MID" | "LARGE";
export type AgentSlotKind =
  | "PREMARKET_0845"
  | "AUCTION_0926"
  | "INTRADAY_ALERT"
  | "POSTMARKET_1525"
  | "POSTMARKET_1730";

export interface MarketGateSnapshot {
  emotion_stage: string;
  index_regime: string;
  capital_tier: string;
  arbitration_rule_id: string;
  position_cap_pct: number;
  single_pos_cap_pct: number;
  primary_personas: string[];
  muted_personas: string[];
  arbitration_decision: string;
  explicit_conflict_disclosure: string;
  hard_vetoes: string[];
  allow_new_buy: boolean;
  market_stage?: string;
  market_temp?: number | null;
  market_known?: boolean;
  market_cap_pct?: number | null;
  zt_cnt?: number | null;
  dt_cnt?: number | null;
  break_rate?: number | null;
  trade_date?: string;
}

export interface AgentRawIntelItem {
  item_id: string;
  market: string;
  trade_date: string;
  source_tier: string;
  source_name: string;
  category: string;
  title: string;
  summary: string;
  url: string;
  published_at: string;
  symbols: string[];
  themes: string[];
  atlas_tracks: string[];
  importance_score: number;
  materiality_passed: boolean;
}

export interface AgentCatalystItem {
  catalyst_id: string;
  run_id: string;
  trade_date: string;
  title: string;
  event_type: string;
  strength: string;
  direction: string;
  summary: string;
  themes: string[];
  atlas_track_key: string;
  atlas_part_id: string;
  evidence_item_ids: string[];
}

export interface AgentPickBullPoint {
  label: string;
  detail: string;
  evidence_ids?: string[];
}

export interface AgentPickItem extends Pick<ApiAgentPick, "early_setup_type" | "early_setup_label"> {
  synced?: boolean;
  setup_type?: "TREND_BREAKOUT" | "PULLBACK_DIP" | "BOARD_RELAY" | "EARLY_LURK" | "WAVE2_REIGNITE" | string;
  setup_label?: string;
  setup_reason?: string;
  pick_id: string;
  run_id: string;
  catalyst_id: string;
  trade_date: string;
  symbol: string;
  name: string;
  industry: string;
  style_mode: string;
  grade: "S" | "A" | "B" | "AVOID" | string;
  composite_score: number;
  quant_score: number;
  catalyst_score: number;
  conviction_summary: string;
  bull_points: AgentPickBullPoint[];
  risk_counterpoints: string[];
  quant_facts: Record<string, unknown> & { candidate_sources?: string[];
    four_elements?: Record<"core_catalyst"|"structure_entry"|"capital_verify"|"fatal_counterpoint",string> };
  strike_low: number;
  strike_high: number;
  stop_price: number;
  target_price: number;
  rr_ratio: number;
  atlas_track_key: string;
  atlas_part_id: string;
  arbitration_rule_id: string;
  auto_sync_eligible: boolean;
}

export interface AgentDailyBriefItem {
  brief_id: string;
  trade_date: string;
  slot_kind: AgentSlotKind | string;
  run_id: string;
  emotion_stage: string;
  index_regime: string;
  arbitration_rule_id: string;
  position_cap_pct: number;
  engine_mode: string;
  title: string;
  summary_md: string;
  structured: Record<string, unknown>;
  created_at: string;
}

export type AdvisorDecision = "ACCEPT" | "MODIFY_ACCEPT" | "REJECT" | "UNDO";
export type ResolveSuggestion = (
  id: string,
  decision: AdvisorDecision,
  overrides?: Record<string, unknown>
) => Promise<void>;
export type ObservationAction = "ADD_RESEARCH_POOL" | "ADD_WATCHLIST";
export interface ObservationResult {
  symbol: string;
  existing?: boolean;
  group_name?: string;
  retained?: boolean;
  plan_status?: string;
}
export interface UserTradingProfile {
  revision: number;
  authorized_at: string | null;
  user_id: string;
  capital_tier: AgentCapitalTier | string;
  primary_style: string;
  preferred_style: AgentStyleMode | string;
  max_single_pos_pct: number;
  max_drawdown_alert_pct: number;
  enable_intraday_sentinel: boolean;
  enable_auction_check: boolean;
  auto_sync_enabled: boolean;
  sync_watchlist: boolean;
  sync_research_pool: boolean;
  sync_review_plan: boolean;
  watchlist_retention_days: number;
  last_synced_run_id: string;
  last_synced_trade_date: string | null;
}

export type AdvisorPreferences = Pick<
  UserTradingProfile,
  | "capital_tier"
  | "max_single_pos_pct"
  | "sync_watchlist"
  | "sync_research_pool"
  | "sync_review_plan"
  | "watchlist_retention_days"
  | "auto_sync_enabled"
>;
export interface AdvisorProfileEdit {
  before: AdvisorPreferences;
  after: AdvisorPreferences;
  revision: number;
  at: string;
  authorized_at: string | null;
}

export interface AgentBriefingsBundle {
  market_gate: MarketGateSnapshot;
  profile: UserTradingProfile;
  sync_status: Record<string, unknown>;
  latest_run: {
    run_id: string;
    trade_date: string;
    run_kind: string;
    style_mode: string;
    engine_mode: string;
    brief_title: string;
    brief_summary: string;
    finished_at: string;
  } | null;
  briefs: AgentDailyBriefItem[];
  catalysts: AgentCatalystItem[];
  picks: AgentPickItem[];
  feed_preview: AgentRawIntelItem[];
}

export interface AgentProposalItem {
  proposal_id: string;
  run_id: string;
  brief_id: string;
  user_id: string;
  symbol: string;
  name: string;
  proposal_type:
    | "BATTLE_PLAN_UPSERT"
    | "MONITOR_RULE_CREATE"
    | "RISK_BOOK_PLAN"
    | "STRATEGY_EVOLUTION"
    | string;
  title: string;
  rationale: string;
  payload: Record<string, unknown>;
  risk_check: Record<string, unknown>;
  status: "PENDING" | "ACCEPTED" | "MODIFIED_ACCEPTED" | "REJECTED" | "EXPIRED" | "REVERSED" | string;
  target_ref_id: string;
  expires_at: string | null;
  resolved_at: string | null;
  created_at: string | null;
}

export interface AgentLedgerItem {
  scope?: "PLATFORM" | "USER";
  decision_id: string;
  trade_date: string;
  symbol: string;
  name: string;
  action_verdict: string;
  primary_persona: string;
  arbitration_rule_id: string;
  emotion_stage: string;
  ref_price: number;
  audit_status: string;
  t1_open_pct: number | null;
  t1_high_pct: number | null;
  t1_close_pct: number | null;
  t3_close_pct: number | null;
  verdict_outcome: string;
  audit_note: string;
}

export interface AgentLedgerScorecard {
  t3_count: number;
  total_decisions: number;
  settled_count: number;
  attack_count: number;
  attack_win_rate_pct: number | null;
  avg_t1_return_pct: number | null;
  avg_t3_return_pct: number | null;
  veto_count: number;
  veto_saved_count: number;
  veto_avoidance_rate_pct: number | null;
  items: AgentLedgerItem[];
}

export interface AgentEpisodicMemory {
  memory_id: string;
  scope: "PLATFORM" | "USER" | string;
  lesson_type: "MISTAKE" | "VETO_WIN" | "PLAYBOOK_WIN" | string;
  emotion_stage: string;
  persona_id: string;
  pattern_tag: string;
  title: string;
  lesson_text: string;
  weight: number;
  is_active: boolean;
  trade_date: string | null;
}

export interface StockAgentVerdictPayload {
  run_kind?: string;
  symbol: string;
  has_verdict: boolean;
  engine_mode?: string;
  pick: AgentPickItem | null;
  catalyst: AgentCatalystItem | null;
  evidence_items: Array<{
    item_id: string;
    source_name: string;
    category: string;
    title: string;
    summary: string;
    url: string;
    published_at: string;
  }>;
}

export interface AtlasOverlayTrack {
  track_key: string;
  catalyst_count: number;
  max_strength: string;
  headline: string;
  part_ids: string[];
  top_picks: Array<{
    pick_id: string;
    symbol: string;
    name: string;
    grade: string;
    part_id: string;
  }>;
}

export interface AtlasOverlaysPayload {
  trade_date: string;
  tracks: Record<string, AtlasOverlayTrack>;
}

export interface AdminAgentOpsConfig {
  llm: {
    llm_configured: boolean;
    base_url: string;
    model: string;
    fast_model?: string;
    reasoning_model?: string;
    engine_mode: string;
  };
  search: {
    enabled: boolean;
    bocha_configured: boolean;
    tavily_configured: boolean;
    preferred_cn: string;
    preferred_global: string;
    status_label: string;
  };
  policy: {
    max_daily_auto_picks: number;
    intraday_poll_minutes: number;
    enable_premarket: boolean;
    enable_auction: boolean;
    enable_intraday: boolean;
    enable_postmarket: boolean;
  };
}

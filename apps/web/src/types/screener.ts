import type { EmotionStageKey } from "./review";
import type { IntradayTrace, StrategyTimelineItem, IntradayTimelineMeta } from "./intradayTimeline";

export interface VolumeScreenerItem {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  price: number;
  pctChg: number;
  volMult: number;
  amountYi: number;
  ma5: number;
  boards: number;
  firstTime: string;
  signalTag: string;
  reasonBrief: string;
}

export interface FirstBoardScreenerItem {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  sectorZtCount: number;
  price: number;
  pctChg: number;
  firstTime: string;
  fdAmountYi: number;
  openTimes: number;
  amountYi: number;
  signalTag: string;
  reasonBrief: string;
}

export interface PullbackScreenerItem {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  price: number;
  pctChg: number;
  amountYi: number;
  firstBoardDate: string;
  daysSinceFirstBoard: number;
  shrinkRatio: number;
  pullbackPct: number;
  ma5: number;
  ma10: number;
  fbOpen: number;
  fbHalfBody: number;
  score: number;
  signalTag: string;
  reasonBrief: string;
}

export interface ScreenerResponse<T> {
  trade_date: string;
  total_scanned?: number;
  total_first_boards?: number;
  matched: number;
  items: T[];
}

export interface ResearchPoolKeyPoint {
  ok: boolean;
  label: string;
  detail: string;
}

export interface ResearchPoolItem {
  version?: string;
  auc_day?: string | null;
  pool_id: string;
  symbol: string;
  code: string;
  name: string;
  source_tag: string;
  ai_grade: "S" | "A" | "B" | "AVOID" | "PENDING";
  pattern_label: string;
  ai_summary: {
    grade_label: string;
    trade_date?: string | null;
    score: number | null;
    industry: string;
    sector_zt_count: number | null;
    price: number | null;
    pct_chg: number | null;
    vol_mult: number | null;
    ma5?: number | null;
    ma10?: number | null;
    peak_chip: number | null;
    why_watch: string;
    risk_counterpoints?: string[];
    bull_points?: string[];
    key_points: ResearchPoolKeyPoint[];
    action_rule: string;
    v3_action_hint?: string;
    hard_stop_price?: number | null;
    tp1_hit?: boolean;
    v3_gate?: {
      passed: boolean;
      checks: Array<{ ok: boolean; label: string; detail: string }>;
    };
  };
  strike_low: number | null;
  strike_high: number | null;
  stop_price: number | null;
  target_price: number | null;
  rr_ratio: number | null;
  analyzed_at: string;
  ma5?: number | null;
  ma10?: number | null;
  peak_chip?: number | null;
  plan_status?: "WATCH" | "READY" | "EXECUTED" | "AUDITED" | "AI_PENDING" | "AI_ARCHIVED" | string;
  origin_type?: string;
  agent_pick_id?: string;
  planned_pct?: number;
  source_strategy?: string;
  added_trade_date?: string;
  alerts_mounted?: boolean;
  audit_t1_open_pct?: number | null;
  audit_t1_high_pct?: number | null;
  audit_t1_close_pct?: number | null;
  audit_t3_close_pct?: number | null;
  audit_note?: string;
  auc_pct?: number | null;
  auc_strength?: number | null;
  auc_signal?: string | null;
  auc_amt_yi?: number | null;
  auc_vol_ratio?: number | null;
  lifecycle_stage?: "WATCHING" | "TRIGGERED" | "HOLDING" | "EXITED" | "ELIMINATED" | string;
  lifecycle_label?: string;
  entry_mode?: "RIGHT_DIP" | "BREAKOUT_RETEST" | "AUC_CONFIRM" | string;
  entry_mode_label?: string;
  entry_price?: number | null;
  entry_date?: string | null;
  tp1_price?: number;
  trailing_stop?: number;
  watch_days?: number;
  exit_reason?: string;
  stage_updated_at?: string | null;
}


// ============================================================================
// PGC-AI v7.0 7-Strategy Arena, Multi-Horizon Verification & Self-Evolving Agent
// ============================================================================

export type StrategyTrackKey = "SHORT_TERM" | "TREND_ROTATION";

export type StrategyId =
  | "vol_breakout"
  | "first_board"
  | "first_board_pullback"
  | "mainline_leader_dip"
  | "weak_to_strong"
  | "hotmoney_resonance"
  | "broken_board_rebound"
  | "r08_weak_to_strong"
  | "auction_hunter"
  | "r03_leader_relay"
  | "r09_anti_nuke"
  | "sector_resonance_trend"
  | "inst_vcp_breakout"
  | "trend_core_dip_v2"
  | "consumer_dividend_rotation";

export type StrategyArenaSelectionId = StrategyId | "resonance" | "opportunities";

export interface StrategyThresholdItem {
  label: string;
  value: string;
}

export interface StrategyGuideSpec {
  category: string;
  category_label: string;
  core_logic: string;
  best_stage_note: string;
  entry_discipline: string;
  risk_warnings: string[];
  exit_discipline: string;
  thresholds: StrategyThresholdItem[];
}

export interface StrategyCategoryMeta {
  key: string;
  label: string;
  order: number;
  default_collapsed: boolean;
}

export interface StrategyGuard {
  level: "pending" | "normal" | "reduce" | "pause";
  reason: string;
  weight: number;
}

interface TrackedOutcomes {
  samples: number;
  sessions: number;
  mean_pct: number | null;
  positive_pct: number | null;
  worst_pct: number | null;
}

export interface StrategyTracking extends TrackedOutcomes {
  horizon: number;
  from: string | null;
  through: string | null;
  waiting: number;
  missing: number;
  guard: StrategyGuard;
  changes: (StrategyGuard & { day: string })[];
  stages: (TrackedOutcomes & { label: string })[];
  recent: { day: string; until: string; symbol: string; result: number }[];
}

export interface MatchedStrategyBadge {
  guard?: StrategyGuard["level"] | "blocked";
  strategy_id: StrategyId;
  short_name: string;
  name: string;
  score: number;
  grade: "S" | "A" | "B";
  signal_tag: string;
}

export interface StrategyResonanceSummary {
  count: number;
  eligible_strategy_count: number;
  excluded_strategy_count: number;
}

export interface StrategyQuadrantSpec {
  x_label: string;
  y_label: string;
  sweet_x: [number, number];
  sweet_y: [number, number];
  sweet_label: string;
}

export interface StrategyArenaSummaryItem {
  tracking?: StrategyTracking;
  strategy_id: StrategyId;
  strategy_track?: StrategyTrackKey;
  eval_horizon?: "T1_T3" | "T10_T20" | string;
  name: string;
  short_name: string;
  tagline: string;
  category?: string;
  category_label?: string;
  category_order?: number;
  today_hit_count?: number;
  stage_blocked?: boolean;
  version_id: string;
  version_tag: string;
  suitability: string;
  suit_tone: "up" | "gold" | "optic" | "down";
  win_rate: number;
  meat_rate: number;
  avg_close_pct: number;
  avg_t10_pct?: number;
  avg_t20_pct?: number;
  big_noodle_rate: number;
  portfolio_return_pct: number;
  verified_picks: number;
  stage_win_rate: number;
  stage_avg_pct: number;
  is_observation_demoted?: boolean;
  observation_warning?: string;
}

export interface StrategyArenaPickItem {
  intraday_trace?: IntradayTrace | null;
  source_strategy?: StrategyId;
  selection_guard?: StrategyGuard;
  risk_unverified?: boolean;
  insufficient_history?: boolean;
  selection_blocked?: boolean;
  protection?: string;
  preferred_stage?: boolean;
  core_paused?: boolean;
  symbol: string;
  code: string;
  name: string;
  industry: string;
  price: number;
  pct_chg: number;
  amount_yi: number;
  score: number;
  grade: "S" | "A" | "B";
  rank_idx: number;
  emotion_stage: EmotionStageKey;
  emotion_temp: number;
  sector_zt_count: number;
  signal_tag: string;
  reason_brief: string;
  strategy_track?: StrategyTrackKey;
  unified_grade?: string;
  fundamental_warnings?: string[];
  lhb_auth_badge?: string;
  sector_countertrend_exempt?: boolean;
  hit_strategy_count?: number;
  matched_strategies?: MatchedStrategyBadge[];
  quadrant: {
    x: number;
    y: number;
    size: number;
    sweet: boolean;
  };
  factors: Record<string, unknown>;
  levels: {
    strike_low: number;
    strike_high: number;
    stop_price: number;
    target_price: number;
    rr_ratio: number;
    ma5: number;
    ma10: number;
  };
}

export interface IntradayMarketObservation {
  up_count: number | null;
  down_count: number | null;
  red_ratio_pct: number | null;
  zt_count: number | null;
  dt_count: number | null;
  break_rate_pct: number | null;
  coverage_note: string;
}

export interface StrategyArenaLiveStatus {
  observation?: IntradayMarketObservation | null;
  is_live: boolean;
  is_trading_session: boolean;
  data_source: string;
  updated_at: string;
  refresh_interval_sec: number;
  first_board_sealed_cnt: number;
  first_board_broken_cnt: number;
  first_board_break_rate: number | null;
  market_break_rate: number | null;
  break_tide_warning: boolean;
}

export interface FirstBoardBrokenAlertItem {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  price: number;
  pct_chg: number;
  first_time: string;
  open_times: number;
  amount_yi: number;
  status: string;
  risk_note: string;
}

export interface StrategyArenaPayload {
  intraday_faded_items?: StrategyTimelineItem[];
  intraday_timeline_meta?: IntradayTimelineMeta;
  stage_verified?: boolean;
  basis?: "archived" | "recomputed" | "current";
  published_at?: string | null;
  trade_date: string;
  history_days: number;
  total_scanned: number;
  sector_scope?: {
    sector_code: string;
    sector_name: string;
    level: string;
    member_count: number;
    unavailable?: boolean;
    strategy_matched_count: number;
    total_returned: number;
  } | null;
  emotion: {
    stage_key: EmotionStageKey;
    stage_label: string;
    temp: number;
    position_cap_pct: number;
    today_banner: string;
    stage_blocked: boolean;
    protection?: string;
    blocked_stage_labels?: string[];
  };
  live_status?: StrategyArenaLiveStatus;
  broken_alerts?: FirstBoardBrokenAlertItem[];
  pending_proposals: number;
  selected_strategy: {
    strategy_id: StrategyArenaSelectionId;
    name: string;
    short_name: string;
    tagline: string;
    best_stages: EmotionStageKey[];
    quadrant: StrategyQuadrantSpec;
    guide?: StrategyGuideSpec;
  };
  active_params: Record<string, unknown>;
  categories?: StrategyCategoryMeta[];
  resonance_summary?: StrategyResonanceSummary;
  strategies: StrategyArenaSummaryItem[];
  items: StrategyArenaPickItem[];
}

export interface StrategyEquityPoint {
  trade_date: string;
  mmdd: string;
  stage_key: EmotionStageKey;
  stage_label: string;
  temp: number;
  pos_cap_pct: number;
  picks_count: number;
  day_signal_pct: number;
  disc_return_pct: number;
  disc_equity_wan: number;
  raw_return_pct: number;
  sh_return_pct: number;
  cy_return_pct: number;
}

export interface StrategyLeaderboardRow {
  version_id: string;
  strategy_id: StrategyId;
  strategy_track?: StrategyTrackKey;
  eval_horizon?: "T1_T3" | "T10_T20" | string;
  strategy_name: string;
  short_name: string;
  version_tag: string;
  status: "ACTIVE" | "SHADOW" | "ARCHIVED";
  verified_picks: number;
  win_rate: number;
  meat_rate: number;
  avg_open_pct: number;
  avg_high_pct: number;
  avg_close_pct: number;
  avg_t1_close_pct?: number;
  avg_t0_o2c_pct?: number;
  is_auction_strategy?: boolean;
  primary_metric_label?: string;
  primary_win_label?: string;
  avg_t3_pct: number;
  avg_t5_pct: number;
  avg_t10_pct?: number;
  avg_t20_pct?: number;
  avg_max_dd_20d_pct?: number;
  sharpe_proxy?: number;
  profit_loss_ratio: number;
  big_noodle_rate: number;
  portfolio_return_pct: number;
  exit_mode?: "split_trail" | "t1_close" | string;
  exit_mode_label?: string;
  avg_hold_days?: number;
  tp1_hit_rate?: number;
  escape_3d_rate?: number;
  portfolio_final_wan: number;
  portfolio_max_dd_pct: number;
  unconstrained_return_pct: number;
  saved_dd_pct: number;
}

export interface StrategyStageCell {
  stage_key: EmotionStageKey;
  stage_label: string;
  count: number;
  win_rate: number;
  avg_close_pct: number;
  noodle_rate: number;
  advice: string;
}

export interface StrategyPerformancePayload {
  window_days: number;
  start_date?: string;
  end_date?: string;
  emotion_stages: Array<{ key: EmotionStageKey; label: string; cap_pct: number }>;
  leaderboard: StrategyLeaderboardRow[];
  equity_series: Array<{
    version_id: string;
    strategy_id: StrategyId;
    label: string;
    status: "ACTIVE" | "SHADOW" | "ARCHIVED";
    points: StrategyEquityPoint[];
  }>;
  benchmark_curve: StrategyEquityPoint[];
  heatmap: Array<{
    strategy_id: StrategyId;
    strategy_name: string;
    version_tag: string;
    exit_mode?: "split_trail" | "t1_close" | string;
    primary_metric_label?: string;
    cells: StrategyStageCell[];
  }>;
}

export interface StrategyHistorySummary {
  total: number;
  verified: number;
  win_rate: number;
  avg_close_pct: number;
  avg_primary_pct: number;
  noodles: number;
  is_split_trail: boolean;
  is_auction: boolean;
}

export interface StrategyHistoryItem {
  trade_date: string;
  strategy_id: StrategyId;
  strategy_name: string;
  symbol: string;
  code: string;
  name: string;
  industry: string;
  rank_idx: number;
  score: number;
  grade: string;
  entry_close: number;
  entry_mode?: "CLOSE" | "AUCTION_OPEN" | string;
  is_auction?: boolean;
  t0_o2c_pct?: number | null;
  pct_chg: number;
  amount_yi: number;
  emotion_stage: EmotionStageKey;
  emotion_label: string;
  emotion_temp: number;
  sector_zt_count: number;
  reason_brief: string;
  next_trade_date: string | null;
  next_open_pct: number | null;
  next_high_pct: number | null;
  next_close_pct: number | null;
  t3_max_pct: number | null;
  t3_close_pct: number | null;
  t5_max_pct: number | null;
  t5_close_pct: number | null;
  split_trail_ret_pct?: number | null;
  exit_reason?: string;
  is_big_noodle: boolean;
  outcome_status: "PENDING" | "PARTIAL" | "COMPLETE";
}

export interface StrategyVersionRecord {
  version_id: string;
  strategy_id: StrategyId;
  strategy_name: string;
  version_tag: string;
  parent_version_id: string;
  status: "ACTIVE" | "SHADOW" | "ARCHIVED";
  params: Record<string, unknown>;
  summary: Record<string, unknown>;
  change_note: string;
  created_at: string;
  promoted_at: string;
}

export interface ShadowForwardEval {
  started_at: string;
  forward_days: number;
  target_days: number;
  forward_picks: number;
  shadow_win_rate: number;
  shadow_avg_close_pct: number;
  shadow_noodle_rate: number;
  shadow_return_pct: number;
  active_win_rate?: number;
  active_avg_close_pct: number;
  active_return_pct?: number;
  excess_avg_close_pct: number;
  excess_return_pct: number;
  verdict: "COLLECTING" | "READY_TO_PROMOTE" | "RECOMMEND_RETIRE" | "HOLD_OBSERVE" | string;
  verdict_label: string;
}

export interface StrategySegmentMetrics {
  verified_picks: number;
  win_rate: number;
  avg_close_pct: number;
  big_noodle_rate: number;
  portfolio_return_pct: number;
  portfolio_max_dd_pct: number;
}

export interface StrategyEvolutionProposal {
  proposal_id: string;
  trade_date: string;
  strategy_id: StrategyId;
  strategy_name: string;
  base_version_id: string;
  proposed_version_tag: string;
  title: string;
  diagnosis_text: string;
  diff_items: Array<{ field: string; old: string; new: string }>;
  proposed_params: Record<string, unknown>;
  baseline_metrics: StrategySegmentMetrics & {
    is_metrics?: StrategySegmentMetrics;
    oos_metrics?: StrategySegmentMetrics;
  };
  proposed_metrics: StrategySegmentMetrics & {
    is_metrics?: StrategySegmentMetrics;
    oos_metrics?: StrategySegmentMetrics;
    split_date?: string;
  };
  attribution: {
    win_traits: string[];
    loss_traits: string[];
    top_winners: Array<{ trade_date: string; symbol: string; name: string; next_close_pct: number }>;
    top_noodles: Array<{ trade_date: string; symbol: string; name: string; next_close_pct: number }>;
  };
  status: "PROPOSED" | "SHADOW" | "ADOPTED" | "DISMISSED";
  shadow_version_id: string;
  engine_mode: string;
  created_at: string;
}

export interface StrategyEvolutionPayload {
  latest_trade_date: string;
  history_days: number;
  overall_brief: string;
  pending_count: number;
  proposals: StrategyEvolutionProposal[];
  shadow_versions: StrategyVersionRecord[];
  version_tree: StrategyVersionRecord[];
}

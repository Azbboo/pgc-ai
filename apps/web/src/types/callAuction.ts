export type AuctionPhase =
  | "PRE_0915"
  | "CANCELABLE_0915_0920"
  | "PREVIEW_0920_0925"
  | "FROZEN_0925"
  | "AFTER_MARKET";

export type AuctionStrategyFilter =
  | "all"
  | "r08_weak_to_strong"
  | "auction_hunter"
  | "r03_leader_relay"
  | "r09_anti_nuke";

export type AuctionVerdictTier =
  | "CORE_MEAT"
  | "HIGH_RISK"
  | "LOCKED_LIMIT"
  | "WATCH"
  | "S_PICK"
  | "A_PICK"
  | "REJECT";

export type AuctionSealState =
  | "new_seal"
  | "add"
  | "stable"
  | "reduce"
  | "gone"
  | "none";

export type AuctionScorerVersion = "v5" | "v6";

export type AuctionDisplayState =
  | "frozen"
  | "recomputed"
  | "observation_only"
  | "warnings_only"
  | "empty"
  | "corrupted_archive"
  | "market_closed"
  | "pre_open";

export type AuctionTailPattern =
  | "SEVERE_DUMP"
  | "MILD_FADE"
  | "TAIL_SURGE"
  | "TAIL_AMBUSH"
  | "DATA_MISSING"
  | "STEADY"
  | "";

export interface AuctionSparkPoint {
  td: string;
  auc_pct: number;
  after_auc_pct?: number | null;
}

export type AuctionSectorGrade = "S" | "A" | "B" | "C";

export interface AuctionSectorBreakdown {
  capital_score: number;
  capital_max: number;
  breadth_score: number;
  breadth_max: number;
  momentum_score: number;
  momentum_max: number;
  catalyst_adj: number;
  bellwether_cnt: number;
  has_net_data: boolean;
  risk_cap_note?: string | null;
}

export interface AuctionSectorBoardItem {
  theme_code: string;
  theme_name: string;
  stock_count: number;
  strong_cnt: number;
  strong_ratio: number;
  auc_net: number;
  auc_buy: number;
  auc_sell: number;
  bs_ratio: number;
  out_ratio: number;
  avg_vr: number;
  avg_chg: number;
  has_net_data: boolean;
  sector_score: number;
  strength_score?: number;
  strength_grade?: AuctionSectorGrade | string;
  strength_label?: string;
  strength_breakdown?: AuctionSectorBreakdown;
  candidate_cnt?: number;
  is_emerging_small: boolean;
  is_fake_strong: boolean;
  is_burst_anomaly?: boolean;
  burst_ratio?: number;
  paired_count?: number;
  avg_live_chg?: number | null;
  after_auc_premium?: number | null;
  live_strong_cnt?: number;
}

export interface AuctionWarningItem {
  symbol: string;
  name: string;
  auc_pct_chg: number;
  auc_amt_yi: number;
}

export interface AuctionCandidateItem {
  symbol: string;
  code: string;
  name: string;
  strategy_tags: string[];
  strategy_labels: string[];
  v6_score?: number | null;
  hunter_score: number;
  hunter_grade: "S" | "A" | "B" | string;
  sector_name: string;
  sector_score: number;
  sector_strength_score?: number;
  sector_strength_grade?: AuctionSectorGrade | string;
  peer_rank: number;
  seal_state: AuctionSealState | string;
  chg_risk_flag: boolean;
  gate_passed: boolean;
  veto_reasons: string[];
  dual_ai_prob: number;
  dual_ai_raw: number;
  pro_score: number;
  k3_risk: number;
  dual_veto: boolean;
  verdict_tier: AuctionVerdictTier | string;
  engine_mode: string;
  m_price: number;
  auc_pct_chg: number;
  open_bid_pct?: number | null;
  tail_pattern?: AuctionTailPattern | string;
  tail_label?: string;
  tail_v6?: number | null;
  tail_60s_chg?: number | null;
  drop_from_0920_peak?: number | null;
  pct_0920?: number | null;
  pct_0924?: number | null;
  pct_0925?: number | null;
  late_smash_zt?: boolean;
  tail_summary?: string;
  tail_hard_block?: boolean;
  tail_warning?: string;
  auc_amt_yi: number;
  auc_vol_ratio: number;
  auc_to_pre_vol_pct: number;
  auc_net_wan: number;
  cur_price?: number | null;
  cur_pct_chg?: number | null;
  after_auc_pct?: number | null;
  high_from_auc_pct?: number | null;
  low_from_auc_pct?: number | null;
  t1_close_pct?: number | null;
  quote_time?: string | null;
  quote_status?: "PRE_OPEN" | "LIVE" | "CLOSED" | string;
  spark_5d?: AuctionSparkPoint[];
  is_sector_supplement?: boolean;
  main_pool_rank?: number | null;
  is_observation?: boolean;
  brief: Record<string, unknown>;
}

export interface AuctionCalibrationBand {
  band_key: string;
  sample_count: number;
  empirical_win_rate: number;
  band_adjust: number;
}

export interface AuctionMatrixPayload {
  display_state?: AuctionDisplayState | string;
  is_observation_only_day?: boolean;
  scorer_version?: AuctionScorerVersion | string;
  recoverable_original?: boolean;
  observation_items?: AuctionCandidateItem[];
  ai_status?: "pending" | "ready" | "degraded" | "quant_only" | "historical" | "recomputed" | string;
  ai_status_label?: string;
  trade_date: string;
  phase: AuctionPhase | string;
  phase_label: string;
  is_frozen: boolean;
  is_historical_replay?: boolean;
  active_sector_filter?: string;
  engine_mode: string;
  emotion: Record<string, unknown>;
  sector_board: AuctionSectorBoardItem[];
  nuclear_warnings: AuctionWarningItem[];
  overheat_warnings: AuctionWarningItem[];
  locked_limit_bellwethers: AuctionCandidateItem[];
  strategy_counts: Record<string, number>;
  candidates: AuctionCandidateItem[];
  calibration_summary: Record<string, number | AuctionCalibrationBand>;
}

export interface AuctionV6OutcomeItem {
  trade_date: string;
  symbol: string;
  is_big_meat: boolean;
  ai_prob?: number | null;
  t1_open_from_auc_pct?: number | null;
  t1_high_from_auc_pct?: number | null;
  t1_close_from_auc_pct?: number | null;
}

export interface AuctionV6OutcomesSummary {
  days: number;
  total: number;
  actual_days?: number;
  big_meat_rate: number | null;
  avg_t1_close_from_auc: number | null;
  items: AuctionV6OutcomeItem[];
}

export interface AuctionOutcomesSummary {
  v6?: AuctionV6OutcomesSummary | null;
  days: number;
  total: number;
  actual_days?: number;
  first_date?: string | null;
  last_date?: string | null;
  big_meat_rate: number | null;
  avg_t0_o2c: number | null;
  avg_t1_close: number | null;
  items: Array<Record<string, unknown>>;
  bands: AuctionCalibrationBand[];
}

export interface AuctionDateItem {
  trade_date: string;
  stock_count: number;
  is_frozen: boolean;
  top_sector_name: string;
  top_sector_score: number;
  emotion_label: string;
}

export interface AuctionDatesPayload {
  dates: AuctionDateItem[];
  latest_date: string;
}

export interface AuctionTickPoint {
  time: string;
  price: number;
  m_price?: number;
  auc_pct_chg: number;
  vol: number;
  auc_amt_wan?: number;
  unmatched_vol: number;
  um_side: "b" | "s" | "" | string;
  auc_to_pre_vol_pct?: number;
}

export interface AuctionSealFrame {
  time: string;
  seal_wan: number;
}

export interface AuctionDailyHistoryPoint {
  trade_date: string;
  mmdd: string;
  m_price: number;
  auc_pct_chg: number;
  auc_amt_yi: number;
  auc_vol_ratio: number;
  auc_to_pre_vol_pct: number;
  auc_net_wan: number;
  close_price: number | null;
  day_pct_chg: number | null;
  after_auc_pct: number | null;
  high_from_auc_pct: number | null;
  low_from_auc_pct: number | null;
  t1_close_pct: number | null;
}

export interface AuctionStockHistoryPayload {
  symbol: string;
  name: string;
  trade_date: string;
  ticks: AuctionTickPoint[];
  pattern_tag: string;
  pattern_tone: "up" | "down" | "gold" | "neutral" | string;
  seal_timeline: AuctionSealFrame[];
  daily_series: AuctionDailyHistoryPoint[];
}

export interface AuctionSectorHistoryPoint {
  trade_date: string;
  mmdd: string;
  sector_score: number;
  strength_score?: number;
  strength_grade?: AuctionSectorGrade | string;
  strong_cnt: number;
  stock_count: number;
  auc_net_wan: number;
  avg_auc_chg: number;
  avg_live_chg: number | null;
  after_auc_premium: number | null;
}

export interface AuctionSectorHistoryPayload {
  theme_code: string;
  theme_name: string;
  days: number;
  series: AuctionSectorHistoryPoint[];
}

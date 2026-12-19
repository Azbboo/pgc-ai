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

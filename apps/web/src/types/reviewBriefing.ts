export interface BriefingStock {
  symbol: string;
  code: string;
  name: string;
  pct_chg: number | null;
}
export interface BriefingQuote extends BriefingStock {
  industry: string;
  close: number | null;
}

export interface CapitalCamp {
  camp_key: "INST" | "NORTH" | "HOT_HIGH" | "QUANT" | "LASA";
  camp_label: string;
  tone: "optic" | "purple" | "up" | "gold" | "down";
  buy_yi: number | null;
  sell_yi: number | null;
  net_yi: number | null;
  stock_count: number;
  top_themes: string[];
  top_stocks: (BriefingStock & { net_yi: number | null; tag: string })[];
  note: string;
}

export interface CapitalCampsSection {
  data_date: string;
  has_lhb_data: boolean;
  has_etf_flow: boolean;
  dominant_style: string;
  dominant_summary: string;
  camps: CapitalCamp[];
  multi_day_accumulations: (BriefingQuote & {
    days_count: 2 | 3;
    camp_tags: string[];
    cum_net_yi: number;
    today_net_yi: number | null;
    evidence: string;
  })[];
  resonance_locks: (BriefingQuote & {
    inst_net_yi: number;
    hot_net_yi: number;
    hot_traders: string[];
    evidence: string;
  })[];
  sector_money_resonance: {
    sector_name: string;
    level: "CONCEPT" | "INDUSTRY";
    mf_net_yi: number;
    mf_net_5d_yi: number;
    rs_5d_pct: number | null;
    red_ratio_pct: number | null;
    etf_net_yi: number | null;
  }[];
  capital_traps: (BriefingStock & {
    trap_type: "FAKE_INST" | "SOLO_BUY1" | "QUANT_DOM" | "LASA_CROWD";
    trap_label: string;
    amount_yi: number;
    evidence: string;
  })[];
}

export type FocusAiVerdict = "KEEP" | "PROMOTE" | "DEMOTE";
export type FocusRiskStatus = "READY" | "UNAVAILABLE";
export type FocusEmptyReason =
  | "RISK_TIGHTENED"
  | "MODEL_ALL_REJECTED"
  | "RULE_EMPTY"
  | "NOT_PUBLISHED"
  | "UNAVAILABLE"
  | "UNARCHIVED";

export type FocusAiJudgeStatus =
  | "COMPLETED"
  | "DEGRADED"
  | "BUDGET_CAPPED"
  | "NOT_PUBLISHED"
  | "UNARCHIVED"
  | "UNAVAILABLE"
  | (string & {});

export interface FocusWatchlistAiJudge {
  status: FocusAiJudgeStatus;
  run_id?: string | null;
  kind?: "AUTO" | "MANUAL" | "REPLAY" | (string & {}) | null;
  model_used?: string | null;
  note?: string;
  stale?: boolean;
  published_at?: string | null;
  observed_at?: string | null;
  cutoff_at?: string | null;
  model_invoked?: boolean;
  empty_reason?: FocusEmptyReason | null;
  candidate_count?: number | null;
  rejected_count?: number | null;
  as_of_cutoff_cn?: string | null;
  market_mainline_summary?: string | null;
}

export interface FocusQuotaPolicy {
  A: number;
  B: number;
  C: number;
  stage_key: string;
  index_regime: string;
  ban_1b_resonance_today: boolean;
  note: string;
}

export interface FocusRejectedItem {
  symbol: string;
  code: string;
  name: string;
  mainline_tag: string;
  ai_reason: string;
  ai_verdict: "REJECT";
}

export interface FocusProgress {
  run_id: string;
  trade_date: string;
  kind: "AUTO" | "MANUAL" | "REPLAY" | (string & {});
  status: "QUEUED" | "RUNNING" | "COMPLETED" | "DEGRADED" | "BUDGET_CAPPED" | "FAILED" | (string & {});
  offline_only: boolean;
  reused?: boolean;
  picks_count?: number | null;
  cutoff_at: string;
  published_at: string | null;
  note: string;
  result?: FocusWatchlistSection | null;
}

export interface FocusStock extends Omit<BriefingQuote, "industry"> {
  industry?: string | null;
  amount_yi?: number | null;
  tier: "A" | "B" | "C";
  badges: string[];
  evidence: string;
  watch_anchor: string;
  risk_line: string;
  mainline_tag?: string | null;
  ai_verdict?: FocusAiVerdict | null;
  mainline_role?: string | null;
  catalyst_grade?: string | null;
  ai_reason?: string | null;
  invalidation?: string | null;
}

export interface AvoidStock extends BriefingQuote {
  tags: string[];
  reason: string;
  risk_line: string;
}

export interface FocusWatchlistSection {
  tier_a: FocusStock[];
  tier_b: FocusStock[];
  tier_c: FocusStock[];
  avoid_zone: AvoidStock[];
  blocked_symbols?: string[];
  risk_status: FocusRiskStatus;
  risk_version?: 2 | number | null;
  hard_blocked_symbols?: string[] | null;
  soft_warning_symbols?: string[] | null;
  ai_judge?: FocusWatchlistAiJudge | null;
  quota_policy?: FocusQuotaPolicy | null;
  rejected_items?: FocusRejectedItem[] | null;
  summary: {
    tier_a_count: number;
    tier_b_count: number;
    tier_c_count: number;
    avoid_count: number;
    emotion_stance: string;
    quota_note?: string | null;
  };
}

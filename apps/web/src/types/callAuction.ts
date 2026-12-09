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
  is_emerging_small: boolean;
  is_fake_strong: boolean;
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
  hunter_score: number;
  hunter_grade: "S" | "A" | "B" | string;
  sector_name: string;
  sector_score: number;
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
  auc_amt_yi: number;
  auc_vol_ratio: number;
  auc_to_pre_vol_pct: number;
  auc_net_wan: number;
  brief: Record<string, unknown>;
}

export interface AuctionCalibrationBand {
  band_key: string;
  sample_count: number;
  empirical_win_rate: number;
  band_adjust: number;
}

export interface AuctionMatrixPayload {
  trade_date: string;
  phase: AuctionPhase | string;
  phase_label: string;
  is_frozen: boolean;
  engine_mode: string;
  emotion: Record<string, unknown>;
  sector_board: AuctionSectorBoardItem[];
  nuclear_warnings: AuctionWarningItem[];
  overheat_warnings: AuctionWarningItem[];
  locked_limit_bellwethers: AuctionCandidateItem[];
  strategy_counts: Record<string, number>;
  candidates: AuctionCandidateItem[];
  calibration_summary: Record<string, AuctionCalibrationBand>;
}

export interface AuctionOutcomesSummary {
  days: number;
  total: number;
  big_meat_rate: number;
  avg_t0_o2c: number;
  avg_t1_close: number;
  items: Array<Record<string, unknown>>;
  bands: AuctionCalibrationBand[];
}

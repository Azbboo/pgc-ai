import type { IntelCatalystNewsItem } from "./intel";

export interface FlashEvent {
  event_id: string;
  event_time: string;
  theme_id: string;
  sector_name: string;
  anomaly_kind: "IGNITE" | "BLEED" | "LAGGARD" | "ROTATION";
  sector_gain_pct: number;
  zt_count: number;
  igniter_symbol?: string | null;
  headline: string;
  detail_note?: string;
}

export interface ThemeAnatomyStock {
  symbol: string;
  name: string;
  role: string;
  pct: string;
}

export interface ThemeAnatomy {
  theme_id: string;
  theme_name: string;
  heat_score: number;
  sector_gain_pct: number;
  net_inflow_yi: number;
  zt_count: string;
  catalyst_note: string;
  igniters: ThemeAnatomyStock[];
  assists: ThemeAnatomyStock[];
  laggards: ThemeAnatomyStock[];
  dip_linkage_rule: string;
}

export interface ThemeWorkspacePayload {
  trade_date: string;
  summary_kpis: {
    ignite_count: number;
    bleed_count: number;
    laggard_count: number;
    top_inflow_theme: string;
    top_inflow_yi: number;
  };
  intraday_series: {
    minutes: string[];
    camps: Array<{ theme_id: string; theme_name: string; points: number[] }>;
  };
  flash_events: FlashEvent[];
  themes_anatomy: ThemeAnatomy[];
  rotation_dates: Array<{ iso: string; mmdd: string }>;
  rotation_20d: Array<{
    theme_id: string;
    theme_name: string;
    days: Array<{
      trade_date: string;
      mmdd: string;
      heat: number;
      gain_pct: number;
      net_inflow_yi: number;
      catalyst: string;
    }>;
  }>;
}

export interface EchelonResponse {
  trade_date: string;
  ladder_tiers: Array<{
    tier_label: string;
    stocks: Array<{
      symbol: string;
      name: string;
      theme_id: string;
      theme_name: string;
      board_count: number;
      tier_role: string;
      drv_class: string;
      drv_label: string;
      seal_time: string;
      seal_amount_yi: number;
      pct_chg: number;
      turnover_yi: number;
      promotion_status: string;
      note: string;
    }>;
  }>;
  evo_dates: Array<{ iso: string; mmdd: string }>;
  evo_matrix: Array<{
    symbol: string;
    name: string;
    theme_name: string;
    drv_class: string;
    drv_label: string;
    days: Array<{ board_count: number; status: string; pct_chg: number }>;
  }>;
  sankey: {
    nodes: Array<{ id: string; label: string; col: number; tone: string; symbol?: string }>;
    links: Array<{ source: string; target: string; value: number }>;
  };
  treemap: {
    name: string;
    children: Array<{
      name: string;
      theme_id: string;
      gain_pct: number;
      children: Array<{
        name: string;
        symbol: string;
        value: number;
        pct_chg: number;
        drv_class: string;
      }>;
    }>;
  };
}


export interface ThemeRadarItem {
  theme_symbol: string;
  theme_name: string;
  strength: number | null;
  pct_chg: number | null;
  chg_speed: number | null;
  amount_yi: number | null;
  main_net_yi: number | null;
  zt_count: number | null;
  cum_5d_pct?: number | null;
  quadrant_tag?: string;
}

export interface WindLeaderItem {
  symbol: string;
  name: string;
  strength: number | null;
  pct_chg: number | null;
  main_net_yi: number | null;
  themes: string;
}

export interface ThemeTimelineEvent {
  id: string;
  time: string;
  theme_symbol: string;
  theme_name: string;
  pct_chg: number | null;
  strength: number | null;
  kind: string;
}

export interface ThemeRadarBoardPayload {
  trade_date: string;
  market_summary: {
    zt_count: number | null;
    break_count: number | null;
    break_rate: number | null;
    dt_count: number | null;
    max_board: number | null;
    top3_themes: string[];
  };
  themes: ThemeRadarItem[];
  wind_leaders: WindLeaderItem[];
  timeline: ThemeTimelineEvent[];
  catalyst_feed?: IntelCatalystNewsItem[];
}

export interface ThemeConstituentItem {
  symbol: string;
  code: string;
  name: string;
  price: number;
  pctChg: number;
  amountYi: number | null;
  boards: number;
  firstTime: string;
  fdAmountYi: number | null;
  isBreak: boolean;
  roleGroup: string;
}

export interface ThemeHotStockItem {
  symbol: string;
  name: string;
  rank_num: number;
  signal_label: string;
  signal_tone: string;
}

export interface ThemeRadarDetailPayload {
  trade_date: string;
  theme_symbol: string;
  theme_name: string;
  stats: {
    strength: number | null;
    pct_chg: number | null;
    main_net_yi: number | null;
    amount_yi: number | null;
  };
  intraday: {
    minutes: string[];
    curves: Array<{ theme_symbol: string; theme_name: string; points: Array<number | null> }>;
  };
  constituents: ThemeConstituentItem[];
  catalysts?: IntelCatalystNewsItem[];
  hot_stocks?: ThemeHotStockItem[];
  hot_count?: number | null;
  crowded_count?: number | null;
}

export type SafetySpacePoolKey =
  | "all_danger"
  | "limit_10"
  | "limit_20"
  | "limit_30"
  | "ladder_2plus"
  | "hot_10d"
  | "watchlist";

export type SafetySpaceMode = "EXACT" | "SIMPLE";

export type SafetySpaceSortKey =
  | "cum_10d"
  | "t1_pct"
  | "consec_limit"
  | "boards"
  | "danger_first";

export type SafetySpaceFilterKey = "all" | "t1_limit_up" | "near_redline" | "severe_tomorrow" | "ord_3d_imminent";

export type SafetyUrgencyLevel = "CRITICAL_SEVERE" | "IMMINENT_3D" | "WATCH_CONTROL" | "SAFE";

export interface SafetySpaceDayCell {
  day_idx: number;
  trade_date: string;
  mmdd: string;
  label: string;
  pct_chg: number;
  max_safe_pct: number;
  sim_close: number;
  safe_cap_price: number;
  trigger_price: number;
  trigger_pct: number;
  limit_up_price: number;
  status: "LIMIT_UP" | "PARTIAL" | "NO_ROOM" | "TRIGGERED";
  bottleneck: "NONE" | "10D_100" | "30D_200";
  tight_base_date: string;
  rolled_off_date: string;
  rolled_off_close: number;
  window_released: boolean;
  is_overridden: boolean;
  would_trigger: boolean;
}

export interface SafetySpaceStockRow {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  board_kind: string;
  board_label: string;
  limit_ratio_pct: number;
  as_of_date: string;
  reference: string;
  close: number;
  pct_chg: number | null;
  amount_yi: number | null;
  boards: number;
  is_break: boolean;
  seal_time: string;
  fd_amount_yi: number | null;
  dev_10d_pct: number;
  dev_30d_pct: number;
  room_to_trigger_pct: number;
  ord_3d_threshold_pct?: number;
  dev_2d_pct?: number;
  ord_t1_trigger_price?: number;
  ord_t1_trigger_pct?: number;
  ord_triggers_on_limit_up?: boolean;
  severe_triggers_on_limit_up?: boolean;
  urgency_level?: SafetyUrgencyLevel;
  urgency_reason?: string;
  effective_trigger_pct?: number;
  ord_anomaly_count_10d: number;
  ord_anomaly_limit: number;
  ord_anomaly_risk: "SAFE" | "WATCH" | "DANGER";
  risk_level: "SAFE" | "WATCH" | "DANGER";
  t1_safe_cap_price: number;
  t1_trigger_price: number;
  t1_trigger_pct: number;
  t1_max_safe_pct: number;
  t1_status: "LIMIT_UP" | "PARTIAL" | "NO_ROOM" | "TRIGGERED";
  t1_bottleneck: "NONE" | "10D_100" | "30D_200";
  cum_10d_pct: number;
  consec_safe_limit_days: number;
  control_hint: string;
  is_pinned: boolean;
  days: SafetySpaceDayCell[];
}

export interface SafetySpaceMatrixResponse {
  trade_date: string;
  pool: SafetySpacePoolKey;
  pool_label: string;
  mode: SafetySpaceMode;
  assumed_index_pct: number;
  requires_login: boolean;
  is_latest_close: boolean;
  missing: {history: string[]; index: string[]};
  future_dates: Array<{ day_idx: number; iso: string; mmdd: string; label: string }>;
  summary: {
    total_count: number;
    t1_limit_up_count: number;
    near_redline_count: number;
    severe_tomorrow_count?: number;
    ord_3d_imminent_count?: number;
    avg_cum_10d_pct: number | null;
  };
  rows: SafetySpaceStockRow[];
}

export interface SafetySpaceSimulateResponse {
  trade_date: string;
  mode: SafetySpaceMode;
  assumed_index_pct: number;
  baseline_cum_10d_pct: number;
  baseline_consec_limit_days: number;
  delta_cum_10d_pct: number;
  row: SafetySpaceStockRow;
}

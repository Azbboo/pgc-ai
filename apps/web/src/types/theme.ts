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
  strength: number;
  pct_chg: number;
  chg_speed: number;
  amount_yi: number;
  main_net_yi: number;
  zt_count: number;
  cum_5d_pct?: number;
  quadrant_tag?: string;
}

export interface WindLeaderItem {
  symbol: string;
  name: string;
  strength: number;
  pct_chg: number;
  main_net_yi: number;
  themes: string;
}

export interface ThemeTimelineEvent {
  id: string;
  time: string;
  theme_symbol: string;
  theme_name: string;
  pct_chg: number;
  strength: number;
  kind: string;
}

export interface ThemeRadarBoardPayload {
  trade_date: string;
  market_summary: {
    zt_count: number;
    break_count: number;
    break_rate: number;
    dt_count: number;
    max_board: number;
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
  amountYi: number;
  boards: number;
  firstTime: string;
  fdAmountYi: number;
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
    strength: number;
    pct_chg: number;
    main_net_yi: number;
    amount_yi: number;
  };
  intraday: {
    minutes: string[];
    curves: Array<{ theme_symbol: string; theme_name: string; points: number[] }>;
  };
  constituents: ThemeConstituentItem[];
  catalysts?: IntelCatalystNewsItem[];
  hot_stocks?: ThemeHotStockItem[];
  hot_count?: number;
  crowded_count?: number;
}

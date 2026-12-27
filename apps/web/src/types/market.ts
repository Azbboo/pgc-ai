import type { KlineAdjustMode, KlinePeriod, KlineRange } from "./core";

export interface MarketSearchHit {
  quote_day?: string | null;
  symbol: string;
  code: string;
  name: string;
  cnspell: string;
  industry: string;
  market: string;
  price: number | null;
  chg: number | null;
  volMult: number | null;
}

export interface UniversalKlineBar {
  hasTrades?: boolean;
  referenceRatio?: number | null;
  iso: string;
  o: number;
  h: number;
  l: number;
  c: number;
  prev: number;
  pctChg: number;
  turnoverYi: number;
  turnoverKnown?: boolean;
  vMult: number | null;
  ma5: number;
  ma10: number;
  ma20: number;
  ma60: number;
  bollU: number;
  bollL: number;
  dif: number;
  dea: number;
  macd: number;
}

export interface IntradayBarPoint {
  time: string;
  price: number;
  vwap: number;
  volRatio: number | null;
  pct: number | null;
}

export interface UniversalKlineResponse {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  period: KlinePeriod;
  range?: KlineRange;
  adjust_mode?: KlineAdjustMode;
  adj_applied?: boolean;
  bar_count?: number;
  data_origin: string;
  intraday_available?: boolean;
  fetched_at?: string | null;
  is_closed_final?: boolean;
  latest_trade_date?: string | null;
  stale_reason?: string | null;
  quote: {
    price: number;
    prevClose: number;
    turnoverKnown?: boolean;
    open: number;
    high: number;
    low: number;
    pctChg: number;
    turnoverYi: number;
    volMult: number | null;
    ma5: number;
    ma10: number;
    ma20: number;
    ma60: number;
    dif: number;
    dea: number;
    macd: number;
  };
  bars: UniversalKlineBar[];
  intraday_bars: IntradayBarPoint[];
  chip_bins: Array<{ price: number; weight: number }>;
  curated: Record<string, unknown> | null;
}


export interface IndexHistoryPoint {
  iso: string;
  d: string;
  shClose: number;
  shPct: number;
  cyPct: number;
  kcPct: number;
  amtYi: number;
}


export interface KlineMarkerSeatItem {
  side: "BUY" | "SELL";
  seat_name: string;
  trader_name: string;
  role_type: string;
  buy_wan: number;
  sell_wan: number;
  net_wan: number;
  auth_grade: string;
  auth_label: string;
  auth_reason: string;
}

export interface KlineMarkerItem {
  date: string;
  kind: "zt" | "zb" | "lhb_buy" | "lhb_sell";
  short_label: string;
  title: string;
  detail: string;
  pct_chg: number | null;
  close: number | null;
  top_seat: string;
  auth_label: string;
  auth_grade: string;
  net_wan: number;
  seats: KlineMarkerSeatItem[];
}

export interface KlineMarkersPayload {
  symbol: string;
  name: string;
  board_limit_pct: number;
  summary: {
    zt_count: number;
    zb_count: number;
    lhb_count: number;
    high_conf_lhb_count: number;
    latest_dna_tag: string;
  };
  markers: KlineMarkerItem[];
  bar_count: number;
}


export interface DrillPackPayload {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  board_limit_pct: number;
  start_idx: number;
  total_bars: number;
  drill_bars_count: number;
  date_span: string;
  difficulty_tag: string;
  zt_in_drill: number;
  actual_buy_hold_pct: number;
  max_runup_pct: number;
  max_drawdown_pct: number;
  bars: UniversalKlineBar[];
}

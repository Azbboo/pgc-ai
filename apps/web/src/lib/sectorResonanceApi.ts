import { request } from "./httpClient";

export type SectorLevelKey = "SUPER" | "INDUSTRY" | "CONCEPT";
export type SectorResonanceSortKey =
  | "resonance"
  | "pct_1d"
  | "rs_5d"
  | "rs_20d"
  | "mf_net"
  | "intraday"
  | "red_ratio"
  | "vol_ratio"
  | "amount";
export type SectorLifecycleStage = "EMERGING" | "FERMENTING" | "CROWDED" | "NEUTRAL";

export type SectorTrack = "all" | "short" | "trend" | "emerging" | "confirmed" | "rotation" | "crowded";
export interface SectorStagePoint {
  archived?: boolean;
  phase?: string;
  trade_date: string;
  lifecycle_stage: SectorLifecycleStage;
  rank_today: number;
  red_ratio_pct: number;
  resonance_score: number;
}

export interface SectorCoreLeader {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  price: number;
  pct_chg: number;
  amount_yi: number;
  boards: number;
}

export interface SectorResonanceItem {
  member_date?: string | null;
  consecutive_days?: number;
  member_source?: string;
  member_total?: number;
  archived?: boolean;
  phase?: string;
  mf_covered?: number;
  trade_date: string;
  level: SectorLevelKey;
  sector_code: string;
  sector_name: string;
  parent_sector_id: string;
  related_industry?: string;
  member_count: number;
  adv_count: number;
  red_ratio_pct: number;
  avg_pct: number;
  median_pct: number;
  rs_1d_pct: number;
  rs_5d_pct: number;
  rs_20d_pct: number;
  amount_yi: number;
  vol_ratio_5d: number;
  mkt_amt_share_pct: number;
  mf_net_yi: number;
  mf_net_5d_yi: number;
  etf_net_5d_yi: number;
  zt_cnt: number;
  zt_sub_industries: number;
  catalyst_cnt_72h: number;
  close_idx: number;
  above_ma10: boolean;
  above_ma20: boolean;
  rank_today: number;
  rank_delta_3d: number;
  resonance_score: number;
  lifecycle_stage: SectorLifecycleStage;
  lifecycle_label: string;
  reason_brief: string;
  sparkline?: number[];
  core_leaders?: SectorCoreLeader[];
  discovery_tracks?: SectorTrack[];
  stage_history?: SectorStagePoint[];
  history_count?: number;
  has_mf?: boolean;
  has_mf_5d?: boolean;
  has_limits?: boolean;
}

export interface SectorResonanceBoardPayload {
  coverage?: "archived" | "no_members" | "no_quotes" | "thin" | "computed";
  trade_date: string;
  level: SectorLevelKey;
  focus_top5: SectorResonanceItem[];
  membership?: Record<string, string[]>;
  discovery_counts?: Record<SectorTrack, number>;
  offset?: number;
  has_more?: boolean;
  sectors: SectorResonanceItem[];
  sector_pulses: Array<{
    event_id: string;
    event_time: string;
    theme_id: string;
    sector_name: string;
    anomaly_kind: string;
    lifecycle_stage?: SectorLifecycleStage;
    lifecycle_label?: string;
    sector_gain_pct: number;
    zt_count: number;
    igniter_symbol: string;
    headline: string;
    detail_note: string;
  }>;
}

export interface SectorConstituentItem {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  price: number;
  pct_chg: number;
  ret_5d_pct: number;
  vol_ratio_5d: number;
  amount_yi: number;
  mf_net_yi?: number;
  has_mf?: boolean;
  has_ret_5d?: boolean;
  has_vol_5d?: boolean;
  boards: number;
  circ_mv_yi: number;
  pe_ttm: number;
  dv_ratio: number;
  is_lhb?: boolean;
  lhb_net_yi?: number;
  lhb_tags?: string[];
  role_tag?: string;
  tier_tags?: string[];
  note?: string;
}

export type SectorTrendLeader = Pick<SectorConstituentItem, "symbol" | "name" | "ret_5d_pct" | "amount_yi">;

export interface SectorConstituentsPayload {
  trend_count?: number;
  trend_leaders?: SectorTrendLeader[];
  archived?: boolean;
  trade_date: string;
  level: SectorLevelKey;
  sector_code: string;
  sector_name: string;
  member_count: number;
  items: SectorConstituentItem[];
  offset?: number;
  has_more?: boolean;
  eligible_count?: number;
}

export interface SectorHistoryPoint {
  archived?: boolean;
  has_limits?: boolean;
  trade_date: string;
  mmdd: string;
  close_idx: number;
  cum_pct: number;
  bench_cum_pct: number | null;
  excess_pct: number | null;
  pct_chg: number;
  red_ratio_pct: number;
  zt_cnt: number;
  amount_yi: number;
  mkt_amt_share_pct: number;
  mf_net_yi: number | null;
  vol_ratio_5d: number;
  resonance_score: number;
}

export interface SectorIntradayPoint {
  time: string;
  pct_chg: number | null;
  observed: number;
  total: number;
  breadth: number | null;
}

export interface SectorLhbActiveStock {
  symbol: string;
  code: string;
  name: string;
  net_yi: number;
  tags: string[];
  latest_date: string;
}

export interface SectorCapitalSummary {
  mf_1d_yi: number;
  mf_5d_yi: number;
  mf_20d_yi: number;
  amount_1d_yi: number;
  vol_ratio_5d: number;
  mkt_share_1d_pct: number;
  mkt_share_delta_5d: number;
  etf_name: string;
  etf_net_5d_yi: number;
  lhb_hotmoney_5d_yi: number;
  lhb_inst_5d_yi: number;
  lhb_north_5d_yi: number;
  lhb_active_stocks: SectorLhbActiveStock[];
}

export interface SectorHistoryPayload {
  trade_date: string;
  level: SectorLevelKey;
  sector_code: string;
  sector_name: string;
  related_industry?: string;
  member_count?: number;
  lifecycle_stage?: SectorLifecycleStage;
  lifecycle_label?: string;
  reason_brief?: string;
  benchmark_name: string;
  has_benchmark?: boolean;
  pct_1d?: number;
  pct_5d?: number;
  pct_20d?: number;
  red_ratio_pct?: number;
  zt_cnt?: number;
  resonance_score?: number;
  series: SectorHistoryPoint[];
  intraday_curve: SectorIntradayPoint[];
  intraday_archived?: boolean;
  capital_summary: Partial<SectorCapitalSummary>;
  catalysts: Array<{ trade_date: string; title: string; sentiment: string }>;
}

export interface MainlineCompareItem {
  sector_code: string;
  sector_name: string;
  level: SectorLevelKey;
  color: string;
  lifecycle_stage: SectorLifecycleStage;
  lifecycle_label: string;
  pct_1d: number;
  pct_5d: number;
  pct_20d: number;
  cum_window_pct: number | null;
  mf_1d_yi: number;
  mf_5d_yi: number;
  mkt_amt_share_pct: number;
  zt_cnt: number;
  red_ratio_pct: number;
  resonance_score: number;
  cum_series: (number | null)[];
  mf_series: (number | null)[];
  observations: (RotationPoint | null)[];
  intraday_curve?: SectorIntradayPoint[];
}

export type RotationPoint = {
  day: string;
  change: number;
  share: number;
  rank: number;
  breadth: number;
  phase: string;
  archived: boolean;
};
export interface MainlinesComparePayload {
  trade_date: string;
  level: SectorLevelKey;
  days: number;
  dates: string[];
  mmdd_labels: string[];
  benchmark_name: string;
  has_benchmark?: boolean;
  benchmark_series: (number | null)[];
  mainlines: MainlineCompareItem[];
  intraday_archived?: boolean;
}

export const sectorResonanceApi = {
  getBoard: (
    params: {
      level?: SectorLevelKey;
      sort_by?: SectorResonanceSortKey;
      stage?: "ALL" | SectorLifecycleStage;
      track?: SectorTrack;
      include_members?: boolean;
      as_of?: string;
      offset?: number;
      q?: string;
      trade_date?: string;
      limit?: number;
    } = {},
    signal?: AbortSignal
  ) => {
    const qs = new URLSearchParams();
    if (params.level) qs.set("level", params.level);
    if (params.sort_by) qs.set("sort_by", params.sort_by);
    if (params.as_of) qs.set("as_of", params.as_of);
    if (params.include_members) qs.set("include_members", "true");
    if (params.track) qs.set("track", params.track);
    if (params.stage) qs.set("stage", params.stage);
    if (params.q) qs.set("q", params.q);
    if (params.trade_date) qs.set("trade_date", params.trade_date);
    if (params.offset !== undefined) qs.set("offset", String(params.offset));
    if (params.limit !== undefined) qs.set("limit", String(params.limit));
    return request<SectorResonanceBoardPayload>(`/themes/resonance?${qs.toString()}`, { signal });
  },
  getMembers: (
    sectorCode: string,
    params: {
      level?: SectorLevelKey;
      trade_date?: string;
      limit?: number;
      offset?: number;
      peers?: string[];
    } = {}
  ) => {
    const qs = new URLSearchParams();
    if (params.level) qs.set("level", params.level);
    if (params.trade_date) qs.set("trade_date", params.trade_date);
    if (params.offset !== undefined) qs.set("offset", String(params.offset));
    if (params.limit !== undefined) qs.set("limit", String(params.limit));
    if (params.peers?.length) qs.set("peers", params.peers.join(","));
    return request<SectorConstituentsPayload>(
      `/themes/resonance/${encodeURIComponent(sectorCode)}/members?${qs.toString()}`
    );
  },
  getHistory: (
    sectorCode: string,
    params: { level?: SectorLevelKey; days?: number; intraday?: boolean; trade_date?: string } = {}
  ) => {
    const qs = new URLSearchParams();
    if (params.level) qs.set("level", params.level);
    if (params.intraday !== undefined) qs.set("intraday", String(params.intraday));
    if (params.days !== undefined) qs.set("days", String(params.days));
    if (params.trade_date) qs.set("trade_date", params.trade_date);
    return request<SectorHistoryPayload>(
      `/themes/resonance/${encodeURIComponent(sectorCode)}/history?${qs.toString()}`
    );
  },
  getMainlinesCompare: (
    params: {
      level?: SectorLevelKey;
      days?: number;
      intraday?: boolean;
      top_n?: number;
      trade_date?: string;
      selected?: string;
    } = {}
  ) => {
    const qs = new URLSearchParams();
    if (params.level) qs.set("level", params.level);
    if (params.intraday !== undefined) qs.set("intraday", String(params.intraday));
    if (params.days !== undefined) qs.set("days", String(params.days));
    if (params.selected) qs.set("selected", params.selected);
    if (params.top_n !== undefined) qs.set("top_n", String(params.top_n));
    if (params.trade_date) qs.set("trade_date", params.trade_date);
    return request<MainlinesComparePayload>(`/themes/mainlines/compare?${qs.toString()}`);
  },
};

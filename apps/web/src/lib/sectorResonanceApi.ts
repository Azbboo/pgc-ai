import { request } from "./httpClient";

export type SectorLevelKey = "SUPER" | "INDUSTRY" | "CONCEPT";
export type SectorResonanceSortKey = "resonance" | "rs_5d" | "red_ratio" | "vol_ratio" | "amount";
export type SectorLifecycleStage = "EMERGING" | "FERMENTING" | "CROWDED" | "NEUTRAL";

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
  trade_date: string;
  level: SectorLevelKey;
  sector_code: string;
  sector_name: string;
  parent_sector_id: string;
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
  core_leaders?: SectorCoreLeader[];
}

export interface SectorResonanceBoardPayload {
  trade_date: string;
  level: SectorLevelKey;
  focus_top5: SectorResonanceItem[];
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
  boards: number;
  circ_mv_yi: number;
  pe_ttm: number;
  dv_ratio: number;
}

export interface SectorConstituentsPayload {
  trade_date: string;
  level: SectorLevelKey;
  sector_code: string;
  sector_name: string;
  member_count: number;
  items: SectorConstituentItem[];
}

export const sectorResonanceApi = {
  getBoard: (params: {
    level?: SectorLevelKey;
    sort_by?: SectorResonanceSortKey;
    stage?: "ALL" | SectorLifecycleStage;
    q?: string;
    trade_date?: string;
    limit?: number;
  } = {}) => {
    const qs = new URLSearchParams();
    if (params.level) qs.set("level", params.level);
    if (params.sort_by) qs.set("sort_by", params.sort_by);
    if (params.stage) qs.set("stage", params.stage);
    if (params.q) qs.set("q", params.q);
    if (params.trade_date) qs.set("trade_date", params.trade_date);
    if (params.limit !== undefined) qs.set("limit", String(params.limit));
    return request<SectorResonanceBoardPayload>(`/themes/resonance?${qs.toString()}`);
  },
  getMembers: (
    sectorCode: string,
    params: { level?: SectorLevelKey; trade_date?: string; limit?: number } = {}
  ) => {
    const qs = new URLSearchParams();
    if (params.level) qs.set("level", params.level);
    if (params.trade_date) qs.set("trade_date", params.trade_date);
    if (params.limit !== undefined) qs.set("limit", String(params.limit));
    return request<SectorConstituentsPayload>(
      `/themes/resonance/${encodeURIComponent(sectorCode)}/members?${qs.toString()}`
    );
  },
};

export type DiffusionStageKey = "IGNITING" | "LURKING" | "CLIMAX";
export type DiffusionLensKey = "relative_lag" | "leader_spillover" | "industry_chain";

export interface DiffusionLensSpec {
  key: DiffusionLensKey;
  label: string;
  desc: string;
}

export interface DiffusionParentNode {
  id: string;
  theme_symbol: string;
  label: string;
  tier_tag: string;
  trend_pos: string;
  pct_chg: number;
  cum_5d_pct: number | null;
  cum_10d_pct: number | null;
  net_5d_yi: number | null;
  coverage_note?: string;
  zt_count: number;
  catalyst_reason: string;
}

export interface DiffusionStockPoolItem {
  symbol: string;
  code: string;
  name: string;
  role: string;
  role_type: "ANCHOR" | "CATCHUP" | "LURK";
  price: number;
  pct_chg: number;
  cum_5d_pct?: number | null;
  vol_mult_5d?: number | null;
  ma5_dev_pct?: number | null;
  amount_yi: number;
  boards: number;
  reason: string;
}

export interface DiffusionBranchNode {
  id: string;
  parent_id: string;
  parent_name: string;
  theme_symbol: string;
  label: string;
  stage_key: DiffusionStageKey;
  stage_label: string;
  stage_tone: "gold" | "optic" | "up" | string;
  stage_hint: string;
  pct_chg: number;
  cum_5d_pct: number | null;
  lag_vs_parent_5d?: number | null;
  today_accel?: number | null;
  main_net_yi: number | null;
  coverage_note?: string;
  zt_count: number;
  overlap_count: number;
  purity_pct?: number;
  lift_score?: number;
  chain_matched: boolean;
  chain_tier_key?: string;
  chain_tier_label?: string;
  lens_badge?: string;
  lens_reason?: string;
  relevance_score: number;
  stock_pool?: DiffusionStockPoolItem[];
}

export interface DiffusionStockNode extends DiffusionStockPoolItem {
  id: string;
  branch_ids: string[];
  parent_ids: string[];
}

export interface DiffusionLinkItem {
  id: string;
  parent_id: string;
  branch_id: string;
  stock_id: string;
  symbol: string;
  stock_name: string;
  stage_key: DiffusionStageKey;
  role_type: "ANCHOR" | "CATCHUP" | "LURK";
  weight: number;
  reason: string;
}

export interface DiffusionLensPayload {
  summary: {
    parent_count: number;
    branch_count: number;
    igniting_count: number;
    lurking_count: number;
    climax_count: number;
    lurk_stock_count: number;
  };
  parent_nodes: DiffusionParentNode[];
  branch_nodes: DiffusionBranchNode[];
  stock_nodes: DiffusionStockNode[];
  links: DiffusionLinkItem[];
}

export interface DiffusionMapData extends DiffusionLensPayload {
  trade_date: string;
  default_lens?: DiffusionLensKey;
  available_lenses?: DiffusionLensSpec[];
  lenses?: Partial<Record<DiffusionLensKey, DiffusionLensPayload>>;
}

export interface DiffusionDeepDiveResponse {
  theme_name: string;
  trade_date: string;
  engine: string;
  content: string;
}

export type AnatomyTrackKind = "hardware_3d" | "geo_map" | "macro_flow";

export type BuiltinAnatomyTrackKey =
  | "humanoid_robot"
  | "ai_compute_rack"
  | "commercial_aerospace"
  | "semiconductor_fab"
  | "solid_state_battery"
  | "low_altitude_evtol"
  | "autonomous_driving"
  | "nuclear_fusion"
  | "ai_edge_devices"
  | "bci_med_robot"
  | "uhv_smart_grid"
  | "el_nino_climate"
  | "red_sea_geopolitics"
  | "fed_rate_cut_cycle"
  | "global_minerals_map"
  | "tariff_substitution_map"
  | "ai_agent_apps"
  | "ma_debt_soe_reform"
  | "chemical_price_cycle"
  | "stablecoin_crossborder_pay"
  | "post_quantum_crypto";

export type AnatomyTrackKey = BuiltinAnatomyTrackKey | (string & {});

export type AnatomyTrackSource = "builtin" | "public" | "user";

export interface EmergingRadarItem {
  theme_name: string;
  pct_chg: number | null;
  zt_count: number | null;
  net_inflow_yi: number | null;
  catalyst_note: string;
  sample_stocks: string[];
}

export type AtlasColorMode = "today_pct" | "cum_5d" | "laggard_ambush" | "structural";

export interface AnatomyGeoPoint {
  lon: number;
  lat: number;
  label: string;
}

export interface AnatomyStockItem {
  symbol: string;
  code: string;
  name: string;
  part_note: string;
  price: number;
  pct_chg: number | null;
  cum_5d_pct: number | null;
  cum_20d_pct: number | null;
  vol_mult_1d?: number | null;
  vol_mult_5d: number | null;
  ma5_dev_pct: number | null;
  amount_yi: number | null;
  boards: number;
  role: string;
  role_type: "ANCHOR" | "CATCHUP" | "LURK" | "HIGH" | "PENDING";
  reason: string;
}

export interface AnatomyPartItem {
  part_id: string;
  code: string;
  name: string;
  tier_label: string;
  cost_share_pct: number;
  cost_range_label: string;
  hotspot_x: number;
  hotspot_y: number;
  callout_side: "left" | "right";
  callout_y: number;
  accent: "optic" | "emerald" | "gold" | "up" | "purple" | string;
  barrier_tag: string;
  description: string;
  geo_lon?: number | null;
  geo_lat?: number | null;
  geo_region?: string;
  causal_bridge?: string;
  causal_effect?: string;
  pct_chg: number | null;
  cum_5d_pct: number | null;
  cum_20d_pct: number | null;
  lag_vs_track_5d: number | null;
  today_accel: number | null;
  total_amount_yi: number | null;
  zt_count: number;
  up_count: number;
  stock_count: number;
  universe_count: number;
  sample_5d: number;
  sample_20d: number;
  stage_key: DiffusionStageKey | "UNKNOWN";
  stage_label: string;
  stage_tone: string;
  stage_hint: string;
  leader_name: string;
  leader_pct: number | null;
  low_pos_count: number;
  stocks: AnatomyStockItem[];
}

export interface AnatomyTrackSummary {
  track_key: AnatomyTrackKey;
  name: string;
  short_name: string;
  kind?: AnatomyTrackKind;
  category_label?: string;
  source?: AnatomyTrackSource;
  part_count: number;
  stock_count: number;
  universe_count: number;
  sample_5d: number;
  sample_20d: number;
  pct_chg: number | null;
  cum_5d_pct: number | null;
  cum_20d_pct: number | null;
  total_amount_yi: number | null;
  zt_count: number;
}

export interface AnatomyActiveTrack extends AnatomyTrackSummary {
  subtitle: string;
  unit_cost_ref: string;
  weight_label?: string;
  geo_origin?: AnatomyGeoPoint | null;
  geo_waypoints?: AnatomyGeoPoint[];
  causal_root?: string;
  causal_root_sub?: string;
  strongest_part_code: string;
  strongest_part_name: string;
  strongest_part_pct: number | null;
  laggard_part_code: string;
  laggard_part_name: string;
  laggard_part_lag_5d: number | null;
  parts: AnatomyPartItem[];
}

export interface HardwareAnatomyPayload {
  trade_date: string;
  has_live_quotes: boolean;
  cost_disclaimer: string;
  tracks_index: AnatomyTrackSummary[];
  emerging_radar?: EmergingRadarItem[];
  active_track: AnatomyActiveTrack;
}

export interface PanoramicDraftStock {
  symbol: string;
  name: string;
  part_note: string;
}

export interface PanoramicDraftPart {
  part_id: string;
  code: string;
  name: string;
  tier_label: string;
  cost_share_pct: number;
  barrier_tag: string;
  description: string;
  causal_bridge: string;
  causal_effect: string;
  accent?: string;
  geo_lon?: number | null;
  geo_lat?: number | null;
  geo_region?: string;
  stocks: PanoramicDraftStock[];
}

export interface PanoramicTrackDraft {
  track_key?: string;
  name: string;
  short_name: string;
  kind: "macro_flow" | "geo_map";
  subtitle: string;
  unit_cost_ref: string;
  causal_root: string;
  causal_root_sub: string;
  geo_origin?: AnatomyGeoPoint | null;
  match_keywords?: string[];
  parts: PanoramicDraftPart[];
}

export interface PanoramicTrackGenerateResponse {
  draft: PanoramicTrackDraft;
  verification: {
    engine: string;
    verified_stock_count: number;
    discarded_count: number;
    discarded_names: string[];
    ground_truth_hits: number;
    trade_date: string;
  };
}

export interface PanoramicTrackSaveResponse {
  track_key: string;
  source: "user" | "public";
  discarded_names: string[];
}

export type HoldingConfidenceStatus = "ACTIVE" | "WATCH" | "SUSPECTED_EXIT";
export type HoldingsScope = "hotmoney" | "hotmoney_inst" | "all_active";
export type HoldingsMode = "calibrated" | "raw_net";

export interface HoldingPositionDetail {
  holder_key: string;
  holder_name: string;
  role_type: string;
  tier: string;
  symbol: string;
  stock_name: string;
  industry: string;
  est_holding_yi: number;
  est_holding_wan: number;
  cost_basis_yi: number;
  raw_net_yi: number;
  total_buy_yi: number;
  total_sell_yi: number;
  unrealized_pct: number;
  first_buy_date: string;
  last_buy_date: string;
  last_event_date: string;
  days_since_buy: number;
  events_count: number;
  branches_count: number;
  status: HoldingConfidenceStatus;
  status_label: string;
  exit_reason: string;
  latest_close: number;
  latest_pct_chg: number;
}

export interface StockHoldingRankItem {
  symbol: string;
  stock_name: string;
  industry: string;
  latest_close: number;
  latest_pct_chg: number;
  est_holding_yi: number;
  est_holding_wan: number;
  active_holding_yi: number;
  total_buy_yi: number;
  total_sell_yi: number;
  holder_count: number;
  active_holder_count: number;
  watch_holder_count: number;
  suspected_exit_count: number;
  weighted_unrealized_pct: number;
  latest_buy_date: string;
  overall_status: HoldingConfidenceStatus;
  overall_status_label: string;
  holders: HoldingPositionDetail[];
}

export interface TraderHoldingRankItem {
  holder_key: string;
  holder_name: string;
  role_type: string;
  tier: string;
  est_holding_yi: number;
  est_holding_wan: number;
  active_holding_yi: number;
  stock_count: number;
  active_stock_count: number;
  suspected_exit_count: number;
  weighted_unrealized_pct: number;
  latest_buy_date: string;
  positions: HoldingPositionDetail[];
}

export interface StockHoldingsPayload {
  days: number;
  actual_days: number;
  latest_trade_date: string;
  scope: HoldingsScope;
  mode: HoldingsMode;
  include_suspected_exit: boolean;
  items: StockHoldingRankItem[];
  total: number;
}

export interface TraderHoldingsPayload {
  days: number;
  actual_days: number;
  latest_trade_date: string;
  scope: HoldingsScope;
  mode: HoldingsMode;
  include_suspected_exit: boolean;
  items: TraderHoldingRankItem[];
  total: number;
}

export interface SingleStockHoldingsPayload {
  symbol: string;
  days: number;
  actual_days: number;
  latest_trade_date: string;
  scope: HoldingsScope;
  mode: HoldingsMode;
  est_holding_yi: number;
  active_holding_yi: number;
  holder_count: number;
  active_holder_count: number;
  weighted_unrealized_pct: number;
  positions: HoldingPositionDetail[];
}

export interface SingleTraderHoldingsPayload {
  days: number;
  actual_days: number;
  latest_trade_date: string;
  scope: HoldingsScope;
  mode: HoldingsMode;
  trader_name: string;
  est_holding_yi: number;
  active_holding_yi: number;
  stock_count: number;
  active_stock_count: number;
  weighted_unrealized_pct: number;
  positions: HoldingPositionDetail[];
}

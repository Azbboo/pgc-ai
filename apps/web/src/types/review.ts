export interface DailyReviewThemeItem {
  theme_symbol: string;
  theme_name: string;
  pct_chg: number;
  main_net_yi: number;
  strength: number;
  zt_count: number;
  leaders: Array<{
    symbol: string;
    code: string;
    name: string;
    pct_chg: number;
    boards: number;
  }>;
}

export interface DailyReviewStockItem {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  source: string;
  ai_grade: "S" | "A" | "B" | "AVOID" | "PENDING" | null;
  pattern_label: string;
  price: number | null;
  pct_chg: number | null;
  amount_yi: number | null;
  boards: number;
}

export interface DailyReviewSummaryPayload {
  trade_date: string;
  quote_date: string;
  is_exact_quote_date: boolean;
  top_themes: DailyReviewThemeItem[];
  my_stocks: DailyReviewStockItem[];
}

// --- v5.0 Hot-Money & Veteran Retail Post-Market Review ---

export type EmotionStageKey = "ice" | "start" | "ferment" | "climax" | "diverge" | "ebb" | "unknown";

export interface EmotionStageMeta {
  key: EmotionStageKey;
  label: string;
  idx: number;
}

export interface EmotionPulseMetrics {
  coverage_note: string;
  yes_sample_count: number;
  yes_high_count: number;
  up_count: number | null;
  down_count: number | null;
  flat_count: number | null;
  red_ratio_pct: number | null;
  turnover_yi: number | null;
  turnover_diff_yi: number | null;
  main_net_yi: number | null;
  zt_count: number | null;
  break_count: number | null;
  break_rate_pct: number | null;
  dt_count: number | null;
  max_board: number | null;
  one_word_count: number | null;
  one_word_yi: number | null;
  yes_zt_avg_pct: number | null;
  yes_zt_open_pct: number | null;
  yes_zt_red_rate: number | null;
  yes_high_avg_pct: number | null;
  l1_to_2_rate: number | null;
  l2_up_rate: number | null;
  big_noodle_count: number | null;
  feel_tag: string;
}

export interface EmotionCycleBar {
  iso: string;
  mmdd: string;
  temp: number | null;
  stage_key: EmotionStageKey;
  stage_label: string;
  zt_count: number | null;
  dt_count: number | null;
  max_board: number | null;
  break_rate: number | null;
  deep_retrace: number | null;
  turnover_yi: number | null;
  up_count: number | null;
  down_count: number | null;
}

export interface EmotionHeaderData {
  stage_key: EmotionStageKey;
  stage_label: string;
  stage_index: number;
  stages: EmotionStageMeta[];
  inflection_tag: string;
  temperature: number | null;
  position_cap_pct: number | null;
  tomorrow_expectation: string;
  one_liner: string;
  pulse_metrics: EmotionPulseMetrics;
  cycle_15d: EmotionCycleBar[];
}

export interface MainlineRoleStock {
  symbol: string;
  code: string;
  name: string;
  role: string;
  role_tone: "up" | "gold" | "optic" | "purple" | "down";
  pct_chg: number;
  amount_yi: number;
  boards: number;
  first_time: string;
  fd_amount_yi: number;
  is_break: boolean;
  tag_note: string;
}

export interface MainlineTrendEvidence {
  cum_5d_pct: number;
  cum_10d_pct: number;
  prior_9d_pct: number;
  net_5d_yi: number;
  top_days_5d: number;
  evidence_text: string;
}

export interface MainlineAnatomyItem {
  theme_symbol: string;
  theme_name: string;
  rank: number;
  tier_tag: string;
  trend_pos?: string;
  trend_evidence?: MainlineTrendEvidence;
  pct_chg: number;
  main_net_yi: number;
  zt_count: number;
  strength: number;
  catalyst_reason: string;
  battle_summary: string;
  roles: MainlineRoleStock[];
}

export interface SpaceDragonItem {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  boards: number;
  first_time: string;
  open_times: number;
  fd_amount_yi: number;
  amount_yi: number;
  pct_chg: number;
  seal_quality: string;
  quality_tone: "up" | "gold" | "optic" | "down";
  drv_label: string;
  meta_warn: boolean;
  verdict: string;
}

export interface YesterdayHighFeedbackItem {
  symbol: string;
  code: string;
  name: string;
  pre_boards: number;
  auc_pct: number;
  close_pct: number;
  is_break: boolean;
  promoted: boolean;
  hot_rank: number | null;
  feedback_tag: string;
  feedback_tone: "up" | "gold" | "optic" | "down";
}

export interface LadderGapBucket {
  boards: number;
  count: number;
  names: string[];
}

export type SeatAuthGrade = "HIGH" | "SUSPECT" | "MIXED_QUANT" | "SPOOF_RISK" | "LASA" | "NORMAL";

export interface DragonTigerSeatRow {
  seat_name: string;
  trader_name: string;
  role_type: "HOT" | "INST" | "NORTH" | "LASA" | "QUANT" | "NORMAL";
  buy_wan: number;
  sell_wan: number;
  net_wan: number;
  auth_grade: SeatAuthGrade;
  auth_label: string;
  auth_tone: string;
  auth_reason: string;
}

export interface DragonTigerTraderStock {
  symbol: string;
  code: string;
  name: string;
  pct_chg: number;
  buy_wan: number;
  sell_wan: number;
  net_wan: number;
  side_label: string;
  auth_grade: SeatAuthGrade;
  auth_label: string;
  auth_reason: string;
}

export interface DragonTigerTraderItem {
  name: string;
  style_note: string;
  buy_wan: number;
  sell_wan: number;
  net_buy_wan: number;
  action_tag: string;
  auth_grade: SeatAuthGrade;
  auth_label: string;
  high_conf_count: number;
  suspect_count: number;
  stocks: DragonTigerTraderStock[];
}

export interface DragonTigerStockItem {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  close: number;
  pct_chg: number;
  turnover_rate: number;
  amount_yi: number;
  lhb_buy_yi: number;
  lhb_sell_yi: number;
  lhb_net_yi: number;
  lhb_amount_yi: number;
  lhb_ratio_pct: number;
  reason: string;
  has_seats: boolean;
  category: "hotmoney" | "inst" | "lasa" | "suspect" | "mixed";
  structure_tag: string;
  structure_tone: "up" | "gold" | "optic" | "purple" | "down";
  verdict: string;
  hot_money_tags: string[];
  inst_net_wan: number;
  lasa_buy_wan: number;
  lasa_seat_count: number;
  high_conf_hot_count: number;
  suspect_seat_count: number;
  quant_seat_count: number;
  spoof_warning: string;
  buy_seats: DragonTigerSeatRow[];
  sell_seats: DragonTigerSeatRow[];
}

export interface DragonTigerSection {
  data_date: string;
  has_seat_detail: boolean;
  summary_stats: {
    total_stocks: number;
    hotmoney_buy_stocks: number;
    inst_buy_stocks: number;
    lasa_warn_stocks: number;
    suspect_warn_stocks: number;
    active_traders_count: number;
    high_conf_traders_count: number;
  };
  active_traders: DragonTigerTraderItem[];
  listed_stocks: DragonTigerStockItem[];
}

export interface FlowCapitalNode {
  id: string;
  label: string;
  group: "HOT_HIGH" | "INST_NORTH" | "QUANT_SUSPECT" | "LASA";
  group_label: string;
  auth_grade: SeatAuthGrade;
  auth_label: string;
  net_wan: number;
  gross_wan: number;
  action: "BUY" | "SELL" | "MIXED";
  stock_count: number;
}

export interface FlowThemeNode {
  id: string;
  label: string;
  tier_tag: string;
  trend_pos: string;
  pct_chg: number;
  cum_5d_pct: number;
  cum_10d_pct: number;
  net_wan: number;
}

export interface FlowStockNode {
  id: string;
  symbol: string;
  code: string;
  name: string;
  theme_id: string;
  pct_chg: number;
  lhb_net_yi: number;
  structure_tag: string;
  structure_tone: string;
  high_conf_count: number;
  suspect_count: number;
}

export interface FlowLinkItem {
  id: string;
  capital_id: string;
  theme_id: string;
  stock_id: string;
  symbol: string;
  stock_name: string;
  direction: "BUY" | "SELL";
  amount_wan: number;
  auth_grade: SeatAuthGrade;
  auth_label: string;
  auth_reason: string;
}

export interface FlowMapData {
  trade_date: string;
  summary: {
    high_conf_links: number;
    suspect_links: number;
    quant_links: number;
    lasa_links: number;
    buy_total_yi: number;
    sell_total_yi: number;
  };
  capital_nodes: FlowCapitalNode[];
  theme_nodes: FlowThemeNode[];
  stock_nodes: FlowStockNode[];
  links: FlowLinkItem[];
}

export interface NoodleBrokenItem {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  pct_chg: number;
  high_drawdown_pct: number;
  amount_yi: number;
  open_times: number;
  first_time: string;
  trap_reason: string;
  risk_tag: string;
}

export interface NoodleNukeItem {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  pct_chg: number;
  amount_yi: number;
  trap_reason: string;
  risk_tag: string;
}

export interface NoodleRetraceItem {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  high_pct: number;
  pct_chg: number;
  drawdown_pct: number;
  amount_yi: number;
  trap_reason: string;
  meta_warn: boolean;
}

export interface NoodleWarningsSection {
  loss_summary: string;
  noodle_stats: {
    broken_count: number | null;
    dt_count: number | null;
    deep_retrace_count: number | null;
    high_nuke_count: number;
  };
  broken_boards: NoodleBrokenItem[];
  limit_downs_and_nukes: NoodleNukeItem[];
  deep_retrace_traps: NoodleRetraceItem[];
}

export interface AuctionAnchorItem {
  role: string;
  symbol: string;
  code: string;
  name: string;
  boards: number;
  pct_chg: number;
  amount_yi: number;
  watch_point: string;
}

export interface PlayScriptData {
  headline: string;
  regime_preset: string;
  main_theme_line: string;
  market_read: string;
  first_hand_plan: string;
  second_hand_plan: string;
  avoid_list_note: string;
  anchors: AuctionAnchorItem[];
  full_review_text: string;
}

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
  cum_5d_pct: number;
  cum_10d_pct: number;
  net_5d_yi: number;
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
  cum_5d_pct?: number;
  vol_mult_5d?: number;
  ma5_dev_pct?: number;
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
  cum_5d_pct: number;
  lag_vs_parent_5d?: number;
  today_accel?: number;
  main_net_yi: number;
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

export interface BrokenBoardWatchItem {
  symbol: string;
  code: string;
  name: string;
  pre_boards: number;
  break_day_pct: number;
  was_zhban: boolean;
  watch_grade: "S" | "A" | "B";
  shape_tag: string;
  trigger_rule: string;
  risk_flag: string;
}

export interface HotmoneyReviewPayload {
  industry_sample?: {
    name: string;
    total: number;
    rise: number;
    change: number;
    leaders: { symbol: string; name: string; pct_chg: number }[];
  }[];
  trade_date: string;
  quote_date: string;
  emotion_header: EmotionHeaderData;
  mainline_and_height: {
    mainlines: MainlineAnatomyItem[];
    height_battle: {
      space_dragons: SpaceDragonItem[];
      yesterday_high_feedback: YesterdayHighFeedbackItem[];
      ladder_gaps: LadderGapBucket[];
      gap_alert: string;
      relay_difficulty: string;
      relay_verdict: string;
    };
  };
  dragon_tiger: DragonTigerSection;
  flow_map: FlowMapData;
  diffusion_map?: DiffusionMapData;
  broken_board_watch?: BrokenBoardWatchItem[];
  noodle_warnings: NoodleWarningsSection;
  play_script: PlayScriptData;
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

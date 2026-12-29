import type { CapitalCampsSection, FocusWatchlistSection } from "./reviewBriefing";
export type * from "./reviewBriefing";
import type { DiffusionMapData } from "./reviewDetails";
export type * from "./reviewDetails";

export interface DailyReviewThemeItem {
  theme_symbol: string;
  theme_name: string;
  pct_chg: number;
  main_net_yi: number | null;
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
  cum_5d_pct: number | null;
  cum_10d_pct: number | null;
  prior_4d_pct?: number | null;
  prior_9d_pct: number | null;
  net_5d_yi: number | null;
  top_days_5d: number;
  evidence_text: string;
  coverage_note?: string;
}

export interface MainlineAnatomyItem {
  theme_symbol: string;
  theme_name: string;
  rank: number;
  tier_tag: string;
  trend_pos?: string;
  trend_evidence?: MainlineTrendEvidence;
  pct_chg: number;
  main_net_yi: number | null;
  zt_count: number;
  strength: number;
  catalyst_reason: string;
  battle_summary: string;
  raw_member_count?: number;
  clean_member_count?: number;
  evidence_tier?: number;
  valid_coverage_ok?: boolean;
  strength_source?: string;
  mainline_continuation?: boolean;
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
  auc_pct: number | null;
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
  cum_5d_pct: number | null;
  cum_10d_pct: number | null;
  net_wan: number;
  main_net_yi?: number | null;
  coverage_note?: string;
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
  amount_yi: number | null;
  trap_reason: string;
  risk_tag: string;
  is_limit_down?: boolean;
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
  capital_camps?: CapitalCampsSection;
  focus_watchlist?: FocusWatchlistSection;
  market_regime?: Record<string, unknown>;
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

export type WorkstationView = "watch" | "screener" | "theme" | "echelon" | "review";
export type KlinePeriod = "intraday" | "day" | "week" | "month";
export type KlineRange = "6m" | "1y" | "3y" | "all";
export type SubIndicator = "vol" | "macd";
export type LeftPaneTab = "watchlist" | "plan" | "strong" | "auction" | "hot";
export type RightPaneTab = "copilot" | "intel" | "radar" | "rules";
export type ScenarioKey = "base" | "bull" | "bear";
export type OpticTheme = "midnight" | "daylight";
export type VisualStyle = "precision" | "frosted";
export type ChartLayoutMode = "single" | "dual" | "quad";
export type FlashFilter = "ALL" | "IGNITE" | "BLEED" | "LAGGARD";
export type StreamMode = "LIVE" | "REVIEW";

export interface QuickViewQueueItem {
  symbol: string;
  name?: string;
  tag?: string;
}

export interface RecentStockEntry {
  symbol: string;
  name?: string;
}

export interface StockContextMenuState {
  x: number;
  y: number;
  symbol: string;
  name?: string;
}

export interface AuthUser {
  user_id: string;
  username: string;
  display_name: string;
  role: string;
}

export interface RollingDayPulse {
  d: string;
  iso: string;
  shClose: number;
  zt: number;
  dt: number;
  ceil: number;
  seal: number;
  consecTotal: number;
  promRate: number;
  temp: number;
  amt: string;
  amtYi: number;
  shChg: string;
  cyChg: string;
  kcChg: string;
  shPct: number;
  cyPct: number;
  kcPct: number;
  regime: string;
}

export interface MarketSearchHit {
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
  iso: string;
  o: number;
  h: number;
  l: number;
  c: number;
  prev: number;
  pctChg: number;
  turnoverYi: number;
  vMult: number;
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
  volRatio: number;
  pct: number;
}

export interface UniversalKlineResponse {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  period: KlinePeriod;
  range?: KlineRange;
  bar_count?: number;
  data_origin: string;
  quote: {
    price: number;
    prevClose: number;
    open: number;
    high: number;
    low: number;
    pctChg: number;
    turnoverYi: number;
    volMult: number;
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

export interface WatchlistItem {
  symbol: string;
  code: string;
  name: string;
  group_name: string;
  industry: string;
  price: number | null;
  chg: number | null;
  volMult: number | null;
  boards: number;
}

export interface WatchlistPayload {
  groups: string[];
  items: WatchlistItem[];
}

export interface AuctionScanItem {
  symbol: string;
  name: string;
  matchPrice: number;
  aucPct: number;
  aucAmtYi: number;
  aucVolRatio: number;
  boards?: number;
  signal: string;
}

export interface LimitRadarItem {
  symbol: string;
  name: string;
  themeName?: string;
  boards: number;
  sealTime: string;
  sealAmtYi: number;
  openTimes: number;
  price?: number;
  pctChg: number;
  tag: string;
  note?: string;
}

export interface MonitorRule {
  rule_id: string;
  symbol: string;
  name: string;
  rule_type: "PRICE_BELOW" | "PRICE_ABOVE" | "STOP_LOSS" | "PCT_SURGE" | "VOL_SPIKE";
  rule_label: string;
  threshold: number;
  note: string;
  enabled: boolean;
  live_price: number | null;
  live_pct: number | null;
  dist_pct: number | null;
  last_triggered_at: string | null;
}

export interface SentinelPushItem {
  id: string;
  symbol: string;
  title: string;
  content: string;
  ts: string;
}

export interface RuleAlertItem {
  id: string;
  rule_id: string;
  symbol: string;
  name: string;
  severity: "gold" | "danger";
  live_price: number;
  live_pct: number;
  message: string;
  ts: string;
}

export interface AgentChatMessage {
  id: string;
  agent: string;
  role: "user" | "assistant";
  symbol?: string;
  content: string;
  ts: string;
}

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

export interface PositionSlot {
  slot_idx: number;
  symbol: string;
  name: string;
  theme: string;
  trig: number;
  stop: number;
  target: number;
  planned_pct: number;
  note: string;
  status: string;
  locked_at?: string | null;
  live_price?: number | null;
  live_chg_pct?: number | null;
  dist_to_trig_pct?: number | null;
  dist_to_stop_pct?: number | null;
  dist_to_target_pct?: number | null;
  track_signal?: string | null;
}

export interface TradeMirrorEntry {
  id: string;
  trade_date: string;
  symbol: string;
  name: string;
  mode: "A_CORE_PULLBACK" | "B_CHASE_LAGGARD";
  entry_price: number;
  exit_price: number;
  pnl_pct: number;
  note: string;
}

export interface RiskBookResponse {
  user_id: string;
  sop_regime: string;
  sop_theme: string;
  sop_picks: string[];
  slots: PositionSlot[];
  trade_logs: TradeMirrorEntry[];
  updated_at: string;
}

export interface AuctionJudgeResponse {
  matched_scenario: ScenarioKey;
  scenario_title: string;
  max_position_pct: number;
  directive: string;
  action_checklist: string[];
}

export interface LiveTick {
  symbol: string;
  price: number;
  pct_chg: number;
  vwap: number;
}

export interface ToastNotice {
  id: string;
  title: string;
  description?: string;
  tone: "info" | "success" | "warn" | "danger";
}

// --- v4.0 Full-Market Real Screeners, AI Research Pool & 3-Pane Theme Radar ---

export interface IndexHistoryPoint {
  iso: string;
  d: string;
  shClose: number;
  shPct: number;
  cyPct: number;
  kcPct: number;
  amtYi: number;
}

export interface VolumeScreenerItem {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  price: number;
  pctChg: number;
  volMult: number;
  amountYi: number;
  ma5: number;
  boards: number;
  firstTime: string;
  signalTag: string;
  reasonBrief: string;
}

export interface FirstBoardScreenerItem {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  sectorZtCount: number;
  price: number;
  pctChg: number;
  firstTime: string;
  fdAmountYi: number;
  openTimes: number;
  amountYi: number;
  signalTag: string;
  reasonBrief: string;
}

export interface PullbackScreenerItem {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  price: number;
  pctChg: number;
  amountYi: number;
  firstBoardDate: string;
  daysSinceFirstBoard: number;
  shrinkRatio: number;
  pullbackPct: number;
  ma5: number;
  ma10: number;
  fbOpen: number;
  fbHalfBody: number;
  score: number;
  signalTag: string;
  reasonBrief: string;
}

export interface ScreenerResponse<T> {
  trade_date: string;
  total_scanned?: number;
  total_first_boards?: number;
  matched: number;
  items: T[];
}

export interface ResearchPoolKeyPoint {
  ok: boolean;
  label: string;
  detail: string;
}

export interface ResearchPoolItem {
  pool_id: string;
  symbol: string;
  code: string;
  name: string;
  source_tag: string;
  ai_grade: "S" | "A" | "B" | "AVOID";
  pattern_label: string;
  ai_summary: {
    grade_label: string;
    score: number;
    industry: string;
    sector_zt_count: number;
    price: number;
    pct_chg: number;
    vol_mult: number;
    ma5?: number;
    ma10?: number;
    peak_chip: number;
    why_watch: string;
    key_points: ResearchPoolKeyPoint[];
    action_rule: string;
  };
  strike_low: number;
  strike_high: number;
  stop_price: number;
  target_price: number;
  rr_ratio: number;
  analyzed_at: string;
  ma5?: number;
  ma10?: number;
  peak_chip?: number;
  plan_status?: "WATCH" | "READY" | "EXECUTED" | "AUDITED" | string;
  planned_pct?: number;
  source_strategy?: string;
  added_trade_date?: string;
  alerts_mounted?: boolean;
  audit_t1_open_pct?: number | null;
  audit_t1_high_pct?: number | null;
  audit_t1_close_pct?: number | null;
  audit_t3_close_pct?: number | null;
  audit_note?: string;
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
  ai_grade: "S" | "A" | "B" | "AVOID" | null;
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

export type EmotionStageKey = "ice" | "start" | "ferment" | "climax" | "diverge" | "ebb";

export interface EmotionStageMeta {
  key: EmotionStageKey;
  label: string;
  idx: number;
}

export interface EmotionPulseMetrics {
  up_count: number;
  down_count: number;
  flat_count: number;
  red_ratio_pct: number;
  turnover_yi: number;
  turnover_diff_yi: number;
  main_net_yi: number;
  zt_count: number;
  break_count: number;
  break_rate_pct: number;
  dt_count: number;
  max_board: number;
  one_word_count: number;
  one_word_yi: number;
  yes_zt_avg_pct: number;
  yes_zt_open_pct: number;
  yes_zt_red_rate: number;
  yes_high_avg_pct: number;
  l1_to_2_rate: number;
  l2_up_rate: number;
  big_noodle_count: number;
  feel_tag: string;
}

export interface EmotionCycleBar {
  iso: string;
  mmdd: string;
  temp: number;
  stage_key: EmotionStageKey;
  stage_label: string;
  zt_count: number;
  dt_count: number;
  max_board: number;
  break_rate: number;
  deep_retrace: number;
  turnover_yi: number;
  up_count: number;
  down_count: number;
}

export interface EmotionHeaderData {
  stage_key: EmotionStageKey;
  stage_label: string;
  stage_index: number;
  stages: EmotionStageMeta[];
  inflection_tag: string;
  temperature: number;
  position_cap_pct: number;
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
    broken_count: number;
    dt_count: number;
    deep_retrace_count: number;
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

export interface HotmoneyReviewPayload {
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
  noodle_warnings: NoodleWarningsSection;
  play_script: PlayScriptData;
}

// --- v5.0 Intelligence: Hot Popularity, Hot-Money LHB, Catalysts, Anomaly Redline & Forum Clips ---

export interface IntelHotRankItem {
  symbol: string;
  code: string;
  name: string;
  rank_num: number;
  rank_change: number;
  heat_score: number;
  heat_tag: string;
  sources: string[];
  price: number | null;
  pct_chg: number | null;
  boards: number;
  lhb_profile: string;
  lhb_net_yi: number | null;
  signal_code: "LOW_RESONANCE" | "CROWDED_WARN" | "DIVERGENCE_WATCH" | "NEUTRAL";
  signal_label: string;
  crowd_score: number;
  signal_tone: "up" | "warn" | "gold" | "neutral";
  verdict_text: string;
}

export interface IntelHotRankBoard {
  trade_date: string;
  available_sources: Array<{ id: string; label: string }>;
  items: IntelHotRankItem[];
}

export interface IntelLhbSeat {
  side: "BUY" | "SELL";
  seat_idx: number;
  seat_name: string;
  hot_money_tag: string;
  seat_category: "HOT_MONEY" | "INSTITUTION" | "NORTHBOUND" | "RETAIL_QUANT" | "NORMAL";
  buy_yi: number;
  sell_yi: number;
  net_yi: number;
}

export interface IntelLhbRecord {
  trade_date: string;
  reason: string;
  close: number;
  pct_chg: number;
  buy_yi: number;
  sell_yi: number;
  net_yi: number;
  seat_profile: string;
  profile_note: string;
}

export interface IntelLhbDailyItem {
  symbol: string;
  code: string;
  name: string;
  reason: string;
  close: number;
  pct_chg: number;
  buy_yi: number;
  sell_yi: number;
  net_yi: number;
  seat_profile: string;
  profile_note: string;
  top_buy_tags: string[];
  buy_seats: IntelLhbSeat[];
  sell_seats: IntelLhbSeat[];
}

export interface IntelLhbDailyBoard {
  trade_date: string;
  items: IntelLhbDailyItem[];
}

export interface IntelCatalystNewsItem {
  news_id: string;
  trade_date: string;
  pub_time: string;
  source: string;
  title: string;
  summary: string;
  symbols?: string[];
  themes?: string[];
  sentiment_tag: string;
  matched_by?: string;
}

export interface IntelStockDossier {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  price: number | null;
  pct_chg: number | null;
  boards: number;
  popularity: {
    best_rank: number | null;
    rank_change: number;
    entries: Array<{
      source: string;
      source_label: string;
      rank_num: number;
      rank_change: number;
      heat_score: number;
      heat_tag: string;
    }>;
  };
  crowding: {
    signal_code: "LOW_RESONANCE" | "CROWDED_WARN" | "DIVERGENCE_WATCH" | "NEUTRAL";
    signal_label: string;
    crowd_score: number;
    tone: "up" | "warn" | "gold" | "neutral";
    verdict_text: string;
  };
  anomaly: {
    trade_date: string;
    anomaly_type: string;
    dev_10d_pct: number;
    dev_30d_pct: number;
    room_to_trigger_pct: number;
    risk_level: "SAFE" | "WATCH" | "DANGER";
    forecast_note: string;
  } | null;
  lhb: {
    latest: IntelLhbRecord | null;
    history: IntelLhbRecord[];
    buy_seats: IntelLhbSeat[];
    sell_seats: IntelLhbSeat[];
  };
  catalysts: IntelCatalystNewsItem[];
  related_clips: Array<{
    clip_id: string;
    trade_date: string;
    stance: string;
    logic_note: string;
    cross_grade: string;
    cross_reason: string;
    source_platform: string;
    author_name: string;
    title: string;
  }>;
}

export interface IntelClipMention {
  mention_id: string;
  symbol: string;
  code: string;
  name: string;
  stance: "BULL" | "BEAR" | "PULLBACK" | "WATCH";
  logic_note: string;
  mention_price: number;
  pct_chg?: number;
  boards?: number;
  lhb_profile?: string;
  crowding_label?: string;
  cross_grade: string;
  cross_reason: string;
  ret_3d_pct?: number | null;
  ret_5d_pct?: number | null;
  latest_ret_pct?: number | null;
}

export interface IntelClipItem {
  clip_id: string;
  trade_date: string;
  source_platform: string;
  author_name: string;
  title: string;
  raw_text?: string;
  has_image: boolean;
  ai_summary: string;
  overall_stance: string;
  crowding_warning: string;
  parse_engine: string;
  vision_note?: string;
  created_at: string;
  mentions: IntelClipMention[];
}

export interface IntelAuthorScorecardItem {
  author_name: string;
  platforms: string[];
  clip_count: number;
  total_mentions: number;
  bull_mentions: number;
  crowded_trap_cnt: number;
  evaluated_count: number;
  avg_ret_3d_pct: number | null;
  avg_ret_5d_pct: number | null;
  avg_latest_ret_pct: number | null;
  win_rate_pct: number | null;
  verdict: string;
  tone: "up" | "warn" | "gold" | "neutral";
}

// ============================================================================
// PGC-AI v6.0 Creative Pro-Trader Features (K-Line DNA, Seat Dossier, Drill)
// ============================================================================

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
  pct_chg: number;
  close: number;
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

export interface SeatDossierTradeItem {
  trade_date: string;
  symbol: string;
  code: string;
  name: string;
  industry: string;
  side: "BUY" | "SELL";
  buy_wan: number;
  sell_wan: number;
  net_wan: number;
  seat_name: string;
  auth_grade: string;
  auth_label: string;
  auth_reason: string;
  event_pct_chg: number;
  next_open_pct: number | null;
  next_close_pct: number | null;
  next_verdict: string;
}

export interface SeatDossierPayload {
  trader_name: string;
  trade_date: string;
  scan_days: number;
  profile_hint: string;
  shared_branch_risk: boolean;
  style_tag: string;
  style_tone: "up" | "down" | "gold" | "optic" | "purple";
  style_verdict: string;
  stats: {
    total_appearances: number;
    buy_appearances: number;
    high_conf_count: number;
    high_conf_ratio_pct: number;
    avg_buy_wan: number;
    total_net_yi: number;
    tracked_next_count: number;
    next_open_avg_pct: number | null;
    next_close_avg_pct: number | null;
    next_win_rate_pct: number | null;
  };
  preferred_industries: Array<{ industry: string; count: number; net_wan: number }>;
  recent_trades: SeatDossierTradeItem[];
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

// ============================================================================
// PGC-AI v7.0 6-Strategy Arena, Multi-Horizon Verification & Self-Evolving Agent
// ============================================================================

export type StrategyId =
  | "vol_breakout"
  | "first_board"
  | "first_board_pullback"
  | "mainline_leader_dip"
  | "weak_to_strong"
  | "hotmoney_resonance";

export interface StrategyQuadrantSpec {
  x_label: string;
  y_label: string;
  sweet_x: [number, number];
  sweet_y: [number, number];
  sweet_label: string;
}

export interface StrategyArenaSummaryItem {
  strategy_id: StrategyId;
  name: string;
  short_name: string;
  tagline: string;
  version_id: string;
  version_tag: string;
  suitability: string;
  suit_tone: "up" | "gold" | "optic" | "down";
  win_rate: number;
  meat_rate: number;
  avg_close_pct: number;
  big_noodle_rate: number;
  portfolio_return_pct: number;
  verified_picks: number;
  stage_win_rate: number;
  stage_avg_pct: number;
}

export interface StrategyArenaPickItem {
  symbol: string;
  code: string;
  name: string;
  industry: string;
  price: number;
  pct_chg: number;
  amount_yi: number;
  score: number;
  grade: "S" | "A" | "B";
  rank_idx: number;
  emotion_stage: EmotionStageKey;
  emotion_temp: number;
  sector_zt_count: number;
  signal_tag: string;
  reason_brief: string;
  quadrant: {
    x: number;
    y: number;
    size: number;
    sweet: boolean;
  };
  factors: Record<string, unknown>;
  levels: {
    strike_low: number;
    strike_high: number;
    stop_price: number;
    target_price: number;
    rr_ratio: number;
    ma5: number;
    ma10: number;
  };
}

export interface StrategyArenaPayload {
  trade_date: string;
  history_days: number;
  total_scanned: number;
  emotion: {
    stage_key: EmotionStageKey;
    stage_label: string;
    temp: number;
    position_cap_pct: number;
    today_banner: string;
    stage_blocked: boolean;
  };
  pending_proposals: number;
  selected_strategy: {
    strategy_id: StrategyId;
    name: string;
    short_name: string;
    tagline: string;
    best_stages: EmotionStageKey[];
    quadrant: StrategyQuadrantSpec;
  };
  active_params: Record<string, unknown>;
  strategies: StrategyArenaSummaryItem[];
  items: StrategyArenaPickItem[];
}

export interface StrategyEquityPoint {
  trade_date: string;
  mmdd: string;
  stage_key: EmotionStageKey;
  stage_label: string;
  temp: number;
  pos_cap_pct: number;
  picks_count: number;
  day_signal_pct: number;
  disc_return_pct: number;
  disc_equity_wan: number;
  raw_return_pct: number;
  sh_return_pct: number;
  cy_return_pct: number;
}

export interface StrategyLeaderboardRow {
  version_id: string;
  strategy_id: StrategyId;
  strategy_name: string;
  short_name: string;
  version_tag: string;
  status: "ACTIVE" | "SHADOW" | "ARCHIVED";
  verified_picks: number;
  win_rate: number;
  meat_rate: number;
  avg_open_pct: number;
  avg_high_pct: number;
  avg_close_pct: number;
  avg_t3_pct: number;
  avg_t5_pct: number;
  profit_loss_ratio: number;
  big_noodle_rate: number;
  portfolio_return_pct: number;
  portfolio_final_wan: number;
  portfolio_max_dd_pct: number;
  unconstrained_return_pct: number;
  saved_dd_pct: number;
}

export interface StrategyStageCell {
  stage_key: EmotionStageKey;
  stage_label: string;
  count: number;
  win_rate: number;
  avg_close_pct: number;
  noodle_rate: number;
  advice: string;
}

export interface StrategyPerformancePayload {
  window_days: number;
  start_date?: string;
  end_date?: string;
  emotion_stages: Array<{ key: EmotionStageKey; label: string; cap_pct: number }>;
  leaderboard: StrategyLeaderboardRow[];
  equity_series: Array<{
    version_id: string;
    strategy_id: StrategyId;
    label: string;
    status: "ACTIVE" | "SHADOW" | "ARCHIVED";
    points: StrategyEquityPoint[];
  }>;
  benchmark_curve: StrategyEquityPoint[];
  heatmap: Array<{
    strategy_id: StrategyId;
    strategy_name: string;
    version_tag: string;
    cells: StrategyStageCell[];
  }>;
}

export interface StrategyHistoryItem {
  trade_date: string;
  strategy_id: StrategyId;
  strategy_name: string;
  symbol: string;
  code: string;
  name: string;
  industry: string;
  rank_idx: number;
  score: number;
  grade: string;
  entry_close: number;
  pct_chg: number;
  amount_yi: number;
  emotion_stage: EmotionStageKey;
  emotion_label: string;
  emotion_temp: number;
  sector_zt_count: number;
  reason_brief: string;
  next_trade_date: string | null;
  next_open_pct: number | null;
  next_high_pct: number | null;
  next_close_pct: number | null;
  t3_max_pct: number | null;
  t3_close_pct: number | null;
  t5_max_pct: number | null;
  t5_close_pct: number | null;
  is_big_noodle: boolean;
  outcome_status: "PENDING" | "PARTIAL" | "COMPLETE";
}

export interface StrategyVersionRecord {
  version_id: string;
  strategy_id: StrategyId;
  strategy_name: string;
  version_tag: string;
  parent_version_id: string;
  status: "ACTIVE" | "SHADOW" | "ARCHIVED";
  params: Record<string, unknown>;
  summary: Record<string, unknown>;
  change_note: string;
  created_at: string;
  promoted_at: string;
}

export interface StrategyEvolutionProposal {
  proposal_id: string;
  trade_date: string;
  strategy_id: StrategyId;
  strategy_name: string;
  base_version_id: string;
  proposed_version_tag: string;
  title: string;
  diagnosis_text: string;
  diff_items: Array<{ field: string; old: string; new: string }>;
  proposed_params: Record<string, unknown>;
  baseline_metrics: {
    verified_picks: number;
    win_rate: number;
    avg_close_pct: number;
    big_noodle_rate: number;
    portfolio_return_pct: number;
    portfolio_max_dd_pct: number;
  };
  proposed_metrics: {
    verified_picks: number;
    win_rate: number;
    avg_close_pct: number;
    big_noodle_rate: number;
    portfolio_return_pct: number;
    portfolio_max_dd_pct: number;
  };
  attribution: {
    win_traits: string[];
    loss_traits: string[];
    top_winners: Array<{ trade_date: string; symbol: string; name: string; next_close_pct: number }>;
    top_noodles: Array<{ trade_date: string; symbol: string; name: string; next_close_pct: number }>;
  };
  status: "PROPOSED" | "SHADOW" | "ADOPTED" | "DISMISSED";
  shadow_version_id: string;
  engine_mode: string;
  created_at: string;
}

export interface StrategyEvolutionPayload {
  latest_trade_date: string;
  history_days: number;
  overall_brief: string;
  pending_count: number;
  proposals: StrategyEvolutionProposal[];
  shadow_versions: StrategyVersionRecord[];
  version_tree: StrategyVersionRecord[];
}

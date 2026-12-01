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

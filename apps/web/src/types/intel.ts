// --- v5.0 Intelligence: Hot Popularity, Hot-Money LHB, Catalysts, Anomaly Redline & Forum Clips ---

export interface IntelHotRankItem {
  symbol: string;
  code: string;
  name: string;
  rank_num: number;
  origin_rank?: number;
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
  quote_day?: string | null;
  pct_chg: number | null;
  boards: number;
  popularity: {
    trade_date?: string | null;
    best_rank: number | null;
    rank_change: number | null;
    entries: Array<{
      source: string;
      source_label: string;
      rank_num: number;
      rank_change: number | null;
      heat_score: number;
      heat_tag: string;
    }>;
  };
  crowding: {
    signal_code: "UNAVAILABLE" | "LOW_RESONANCE" | "CROWDED_WARN" | "DIVERGENCE_WATCH" | "NEUTRAL";
    signal_label: string;
    trade_date?: string | null;
    crowd_score: number | null;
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
    t1_safe_cap_price?: number;
    t1_trigger_price?: number;
    t1_status?: "LIMIT_UP" | "PARTIAL" | "NO_ROOM" | "TRIGGERED";
    t1_max_safe_pct?: number;
    consec_safe_limit_days?: number;
    cum_10d_pct?: number;
    ord_anomaly_count_10d?: number;
    ord_anomaly_limit?: number;
    mini_days?: Array<{
      day_idx: number;
      mmdd: string;
      label: string;
      pct_chg: number;
      status: "LIMIT_UP" | "PARTIAL" | "NO_ROOM" | "TRIGGERED";
    }>;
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
  mention_price: number | null;
  latest_trade_date?: string | null;
  pct_chg?: number | null;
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
  t3_close_pct?: number | null;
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
  branches?: Array<{ seat_name: string; count: number }>;
  stats: {
    total_appearances: number;
    buy_appearances: number;
    verified_buy_count?: number;
    high_conf_count: number;
    high_conf_ratio_pct: number;
    avg_buy_wan: number;
    total_net_yi: number;
    tracked_next_count: number;
    next_open_avg_pct: number | null;
    next_close_avg_pct: number | null;
    t3_close_avg_pct?: number | null;
    next_win_rate_pct: number | null;
    noodle_rate_pct?: number | null;
  };
  preferred_industries: Array<{ industry: string; count: number; net_wan: number }>;
  recent_trades: SeatDossierTradeItem[];
}

export interface SeatLeaderboardItem {
  key: string;
  display_name: string;
  role_type: string;
  tier: string;
  style_tag: string;
  branches: Array<{ seat_name: string; count: number; buy_yi: number }>;
  appearances: number;
  buy_count: number;
  verified_buy_count: number;
  total_buy_yi: number;
  total_net_yi: number;
  avg_buy_wan: number;
  t1_open_avg_pct: number | null;
  t1_close_avg_pct: number | null;
  t1_win_rate: number | null;
  t3_close_avg_pct: number | null;
  noodle_rate: number | null;
  tracked_calls: number;
  top_industries: string[];
  latest_trade_date: string;
  latest_stock: string;
  latest_symbol: string;
  is_custom_alias?: boolean;
}

export interface SeatLeaderboardPayload {
  days: number;
  actual_days: number;
  group_by: "trader" | "branch";
  verified_only: boolean;
  alias_count?: number;
  items: SeatLeaderboardItem[];
  total: number;
}

export interface EmergingSeatItem {
  seat_name: string;
  normalized_pattern: string;
  appearances: number;
  buy_count: number;
  total_buy_yi: number;
  total_net_yi: number;
  t1_win_rate: number | null;
  t1_open_avg_pct: number | null;
  t1_close_avg_pct: number | null;
  t3_close_avg_pct: number | null;
  top_stocks: string[];
  latest_trade_date: string;
}

export interface SeatAliasItem {
  alias_id: string;
  seat_pattern: string;
  normalized_pattern: string;
  trader_name: string;
  tier: "S" | "A" | "B";
  style_tag: string;
  min_wan: number;
  typical_wan: number;
  shared_branch_risk: boolean;
  is_active: boolean;
  source: string;
  note: string;
  created_at: string;
  updated_at: string;
}

export type KolReviewStance = "BULL" | "PULLBACK" | "DIVERGE" | "BEAR";
export type KolAuthorTier = "S" | "A" | "B" | "AI";

export interface KolAuthorScorecardSummary {
  verified_calls: number;
  t1_win_rate: number;
  t1_avg_pct: number;
  noodle_rate: number;
  reliability_tag: string;
}

export interface KolReviewItem {
  review_id: string;
  trade_date: string;
  symbol: string;
  stock_name: string;
  author_id: string | null;
  author_name: string;
  author_tier: KolAuthorTier;
  school_tag: string;
  source_platform: string;
  source_url: string;
  published_at: string;
  stance: KolReviewStance;
  summary_text: string;
  key_levels_text: string;
  is_ai_simulated: boolean;
  crosscheck_grade: string;
  crosscheck_note: string;
  entry_close: number | null;
  t1_close_pct: number | null;
  t3_close_pct: number | null;
  outcome_status: string;
  is_system_hot?: boolean;
  scorecard: KolAuthorScorecardSummary | null;
}

export interface KolConsensusSummary {
  bull: number;
  pullback: number;
  diverge: number;
  bear: number;
  real_count: number;
  ai_count: number;
  total: number;
  summary_label: string;
}

export interface StockKolReviewsPayload {
  symbol: string;
  stock_name: string;
  consensus: KolConsensusSummary;
  reviews: KolReviewItem[];
  ondemand_cached: boolean;
  cache_hit?: boolean;
  quota_consumed?: boolean;
  disclaimer: string;
}

export interface KolAuthorItem {
  author_id: string;
  display_name: string;
  tier: "S" | "A" | "B";
  school_tag: string;
  platform_handles: Record<string, string>;
  bio: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  review_count?: number;
  scorecard: (KolAuthorScorecardSummary & {
    window_days?: number;
    total_calls?: number;
    t3_avg_pct?: number;
  }) | null;
}

export interface KolAuthorDetailPayload {
  author: KolAuthorItem;
  scorecard: (KolAuthorScorecardSummary & {
    window_days?: number;
    total_calls?: number;
    t3_avg_pct?: number;
  }) | null;
  recent_reviews: KolReviewItem[];
}

export interface KolBatchBadgeItem {
  symbol: string;
  real_count: number;
  ai_count: number;
  bull: number;
  pullback: number;
  diverge: number;
  bear: number;
  top_tier: KolAuthorTier;
}

export interface KolStanceCounts {
  BULL: number;
  PULLBACK: number;
  DIVERGE: number;
  BEAR: number;
}

export interface KolHotAuthorRef {
  author_id: string | null;
  author_name: string;
  tier: KolAuthorTier;
  school_tag: string;
  reliability_tag: string;
  stance: KolReviewStance;
}

export interface KolHotStockReviewExcerpt {
  review_id: string;
  trade_date: string;
  author_id: string | null;
  author_name: string;
  author_tier: KolAuthorTier;
  source_platform: string;
  source_url: string;
  published_at: string;
  stance: KolReviewStance;
  summary_text: string;
  key_levels_text: string;
  crosscheck_grade: string;
  crosscheck_note: string;
}

export interface KolHotStockItem {
  rank: number;
  symbol: string;
  stock_name: string;
  primary_direction: string;
  directions: string[];
  direction_source: string;
  latest_close: number;
  pct_chg: number;
  consec_boards: number;
  consensus_score: number;
  mention_count: number;
  unique_authors: number;
  sa_author_count: number;
  stance_counts: KolStanceCounts;
  net_bull_count: number;
  risk_flags: string[];
  is_high_risk: boolean;
  top_authors: KolHotAuthorRef[];
  latest_published_at: string;
  reviews: KolHotStockReviewExcerpt[];
}

export interface KolHotDirectionLeadStock {
  symbol: string;
  stock_name: string;
  pct_chg: number;
  consensus_score: number;
  unique_authors: number;
}

export interface KolHotDirectionItem {
  rank: number;
  direction_name: string;
  direction_source: string;
  sector_gain_pct: number;
  consensus_score: number;
  mention_count: number;
  unique_authors: number;
  sa_author_count: number;
  stock_count: number;
  stance_counts: KolStanceCounts;
  risk_flags: string[];
  is_high_risk: boolean;
  leading_stocks: KolHotDirectionLeadStock[];
  stock_symbols: string[];
}

export interface KolHotRankingsPayload {
  days: number;
  anchor_date: string;
  since_date: string;
  hide_high_risk: boolean;
  total_reviews: number;
  total_stocks: number;
  total_directions: number;
  directions: KolHotDirectionItem[];
  stocks: KolHotStockItem[];
}

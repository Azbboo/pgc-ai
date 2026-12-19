export interface BriefingStock {
  symbol: string;
  code: string;
  name: string;
  pct_chg: number | null;
}
export interface BriefingQuote extends BriefingStock {
  industry: string;
  close: number | null;
}

export interface CapitalCamp {
  camp_key: "INST" | "NORTH" | "HOT_HIGH" | "QUANT" | "LASA";
  camp_label: string;
  tone: "optic" | "purple" | "up" | "gold" | "down";
  buy_yi: number | null;
  sell_yi: number | null;
  net_yi: number | null;
  stock_count: number;
  top_themes: string[];
  top_stocks: (BriefingStock & { net_yi: number | null; tag: string })[];
  note: string;
}

export interface CapitalCampsSection {
  data_date: string;
  has_lhb_data: boolean;
  has_etf_flow: boolean;
  dominant_style: string;
  dominant_summary: string;
  camps: CapitalCamp[];
  multi_day_accumulations: (BriefingQuote & {
    days_count: 2 | 3;
    camp_tags: string[];
    cum_net_yi: number;
    today_net_yi: number | null;
    evidence: string;
  })[];
  resonance_locks: (BriefingQuote & {
    inst_net_yi: number;
    hot_net_yi: number;
    hot_traders: string[];
    evidence: string;
  })[];
  sector_money_resonance: {
    sector_name: string;
    level: "CONCEPT" | "INDUSTRY";
    mf_net_yi: number;
    mf_net_5d_yi: number;
    rs_5d_pct: number | null;
    red_ratio_pct: number | null;
    etf_net_yi: number | null;
  }[];
  capital_traps: (BriefingStock & {
    trap_type: "FAKE_INST" | "SOLO_BUY1" | "QUANT_DOM" | "LASA_CROWD";
    trap_label: string;
    amount_yi: number;
    evidence: string;
  })[];
}

export interface FocusStock extends BriefingQuote {
  tier: "A" | "B" | "C";
  badges: string[];
  evidence: string;
  watch_anchor: string;
  risk_line: string;
}

export interface AvoidStock extends BriefingQuote {
  tags: string[];
  reason: string;
  risk_line: string;
}

export interface FocusWatchlistSection {
  tier_a: FocusStock[];
  tier_b: FocusStock[];
  tier_c: FocusStock[];
  avoid_zone: AvoidStock[];
  blocked_symbols?: string[];
  summary: {
    tier_a_count: number;
    tier_b_count: number;
    tier_c_count: number;
    avoid_count: number;
    emotion_stance: string;
  };
}

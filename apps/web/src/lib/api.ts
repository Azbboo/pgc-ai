import type { components as ApiContractComponents } from "@pgc-ai/api-contract";
import type {
  AuctionScanItem,
  AuthUser,
  DailyReviewSummaryPayload,
  DrillPackPayload,
  EchelonResponse,
  FirstBoardScreenerItem,
  HotmoneyReviewPayload,
  IndexHistoryPoint,
  IntelAuthorScorecardItem,
  IntelCatalystNewsItem,
  IntelClipItem,
  IntelHotRankBoard,
  IntelLhbDailyBoard,
  IntelStockDossier,
  KlineMarkersPayload,
  KlinePeriod,
  KlineRange,
  LimitRadarItem,
  MarketSearchHit,
  MonitorRule,
  PositionSlot,
  PullbackScreenerItem,
  ResearchPoolItem,
  RiskBookResponse,
  RollingDayPulse,
  ScreenerResponse,
  SeatDossierPayload,
  StrategyArenaPayload,
  StrategyEvolutionPayload,
  StrategyHistoryItem,
  StrategyId,
  StrategyPerformancePayload,
  ThemeRadarBoardPayload,
  ThemeRadarDetailPayload,
  ThemeWorkspacePayload,
  TradeMirrorEntry,
  UniversalKlineResponse,
  VolumeScreenerItem,
  WatchlistPayload,
} from "@/types/terminal";

type ApiSchemas = ApiContractComponents["schemas"];
export type AgentConfigContract = ApiSchemas["AgentConfigResponse"];
export type LogoutContract = ApiSchemas["LogoutResponse"];
export type AuctionJudgeContractRequest = ApiSchemas["AuctionJudgeRequest"];
export type AuctionJudgeContractResponse = ApiSchemas["AuctionJudgeResponse"];
export type HealthContractResponse = ApiSchemas["HealthResponse"];

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/$/, "") || "http://localhost:8000/api/v1";

export const WS_BASE =
  process.env.NEXT_PUBLIC_WS_BASE_URL?.replace(/\/$/, "") || "ws://localhost:8000/ws/v1";

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function request<T>(
  path: string,
  options: RequestInit & { token?: string | null } = {}
): Promise<T> {
  const { token, headers, ...rest } = options;
  const finalHeaders: Record<string, string> = {
    "Content-Type": "application/json",
    ...(headers as Record<string, string> | undefined),
  };
  if (token) finalHeaders["Authorization"] = `Bearer ${token}`;

  const res = await fetch(`${API_BASE}${path}`, {
    ...rest,
    headers: finalHeaders,
    credentials: "include",
    cache: "no-store",
  });

  if (!res.ok) {
    let detail = `操作失败 (${res.status})`;
    try {
      const errBody = await res.json();
      if (errBody?.detail) detail = String(errBody.detail);
    } catch {
      // ignore
    }
    throw new ApiError(detail, res.status);
  }
  return (await res.json()) as T;
}

export const api = {
  rolling20d: (days = 120) => request<RollingDayPulse[]>(`/overview/rolling20d?days=${days}`),

  dailyReviewSummary: (tradeDate: string, token?: string | null) =>
    request<DailyReviewSummaryPayload>(
      `/review/daily-summary?trade_date=${encodeURIComponent(tradeDate)}`,
      { token }
    ),

  hotmoneyReview: (tradeDate: string) =>
    request<HotmoneyReviewPayload>(
      `/review/hotmoney-panoramic?trade_date=${encodeURIComponent(tradeDate)}`
    ),

  // Full-Market 5,000+ A-Share Lookup & Multi-Period K-Line
  marketSearch: (q: string, limit = 20) =>
    request<MarketSearchHit[]>(`/market/search?q=${encodeURIComponent(q)}&limit=${limit}`),

  syncDirectory: (token: string) =>
    request<{ source: string; count: number; message?: string }>("/market/sync-directory", {
      method: "POST",
      token,
    }),

  kline: (symbol: string, period: KlinePeriod = "day", range: KlineRange = "1y") =>
    request<UniversalKlineResponse>(
      `/market/kline/${encodeURIComponent(symbol)}?period=${encodeURIComponent(period)}&range=${encodeURIComponent(range)}`
    ),

  indexHistory: (days = 60) => request<IndexHistoryPoint[]>(`/market/index-history?days=${days}`),

  // v4.0 Full-Market Real Screeners & AI Research Pool
  screenerVolume: (params: {
    min_vol_mult?: number;
    max_vol_mult?: number;
    min_pct?: number;
    max_pct?: number;
    min_amount_yi?: number;
    bullish_only?: boolean;
  }) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined) qs.set(k, String(v));
    });
    return request<ScreenerResponse<VolumeScreenerItem>>(`/screener/volume?${qs.toString()}`);
  },
  screenerFirstBoards: (params: {
    before_time?: string;
    zero_break_only?: boolean;
    min_fd_yi?: number;
    min_amount_yi?: number;
  }) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined) qs.set(k, String(v));
    });
    return request<ScreenerResponse<FirstBoardScreenerItem>>(`/screener/first-boards?${qs.toString()}`);
  },
  screenerPullback: (params: {
    lookback_days?: number;
    max_shrink_ratio?: number;
    above_ma10_only?: boolean;
  }) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined) qs.set(k, String(v));
    });
    return request<ScreenerResponse<PullbackScreenerItem>>(`/screener/first-board-pullback?${qs.toString()}`);
  },
  screenerRefresh: (token?: string | null) =>
    request<Record<string, unknown>>("/screener/refresh", { method: "POST", token }),

  getResearchPool: (token?: string | null) =>
    request<ResearchPoolItem[]>("/research-pool", { token }),
  addResearchPool: (
    token: string | null,
    symbols: string[],
    source_tag: string,
    opts?: { source_strategy?: string; planned_pct?: number }
  ) =>
    request<ResearchPoolItem[]>("/research-pool/add", {
      method: "POST",
      token,
      body: JSON.stringify({
        symbols,
        source_tag,
        source_strategy: opts?.source_strategy ?? "",
        planned_pct: opts?.planned_pct,
      }),
    }),
  updateBattlePlanMeta: (
    token: string | null,
    symbol: string,
    payload: { plan_status?: string; planned_pct?: number; alerts_mounted?: boolean }
  ) =>
    request<ResearchPoolItem[]>(`/research-pool/${encodeURIComponent(symbol)}/meta`, {
      method: "PATCH",
      token,
      body: JSON.stringify(payload),
    }),
  auditBattlePlan: (token?: string | null) =>
    request<{ audited: number; items: ResearchPoolItem[] }>("/research-pool/audit", {
      method: "POST",
      token,
    }),
  reanalyzeResearchPool: (token?: string | null) =>
    request<ResearchPoolItem[]>("/research-pool/reanalyze", { method: "POST", token }),
  deleteResearchPool: (token: string | null, poolId: string) =>
    request<ResearchPoolItem[]>(`/research-pool/${encodeURIComponent(poolId)}`, {
      method: "DELETE",
      token,
    }),

  // v4.0 3-Pane Real Theme Radar
  themeRadarBoard: (sortBy: "strength" | "pct_chg" | "chg_speed" | "main_net" = "strength", q = "") =>
    request<ThemeRadarBoardPayload>(
      `/theme-radar/board?sort_by=${encodeURIComponent(sortBy)}&q=${encodeURIComponent(q)}`
    ),
  themeRadarDetail: (themeSymbol: string) =>
    request<ThemeRadarDetailPayload>(`/theme-radar/${encodeURIComponent(themeSymbol)}/detail`),

  auctionScan: () => request<AuctionScanItem[]>("/market/auction-scan"),
  limitRadar: () => request<LimitRadarItem[]>("/market/limit-radar"),

  // Personal Watchlist
  getWatchlist: (token?: string | null) => request<WatchlistPayload>("/watchlist", { token }),
  addWatchlist: (token: string, symbol: string, group_name = "默认自选") =>
    request<WatchlistPayload>("/watchlist", {
      method: "POST",
      token,
      body: JSON.stringify({ symbol, group_name }),
    }),
  removeWatchlist: (token: string, symbol: string) =>
    request<WatchlistPayload>(`/watchlist/${encodeURIComponent(symbol)}`, {
      method: "DELETE",
      token,
    }),

  // Real-Time Monitor Rules
  getMonitorRules: (token?: string | null) => request<MonitorRule[]>("/monitor/rules", { token }),
  createMonitorRule: (
    token: string,
    payload: {
      symbol: string;
      name: string;
      rule_type: MonitorRule["rule_type"];
      threshold: number;
      note: string;
    }
  ) =>
    request<MonitorRule>("/monitor/rules", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    }),
  toggleMonitorRule: (token: string, ruleId: string, enabled: boolean) =>
    request<MonitorRule[]>(`/monitor/rules/${encodeURIComponent(ruleId)}`, {
      method: "PATCH",
      token,
      body: JSON.stringify({ enabled }),
    }),
  deleteMonitorRule: (token: string, ruleId: string) =>
    request<MonitorRule[]>(`/monitor/rules/${encodeURIComponent(ruleId)}`, {
      method: "DELETE",
      token,
    }),

  // Stock AI Agents
  agentConfig: () => request<AgentConfigContract>("/agents/config"),
  updateAgentConfig: (
    token: string,
    payload: { base_url?: string; model?: string; api_key?: string }
  ) =>
    request<AgentConfigContract>("/agents/config", {
      method: "PUT",
      token,
      body: JSON.stringify(payload),
    }),
  diagnoseStock: (token: string | null, symbol: string, question: string) =>
    request<{ agent: string; symbol: string; name: string; engine: string; content: string }>(
      "/agents/diagnose",
      { method: "POST", token, body: JSON.stringify({ symbol, question }) }
    ),
  sentinelBrief: (token: string | null, symbol: string | null, event_text: string) =>
    request<{ agent: string; symbol: string; engine: string; content: string }>(
      "/agents/sentinel-brief",
      { method: "POST", token, body: JSON.stringify({ symbol, event_text }) }
    ),
  dailyReview: (token: string | null, tradeDate?: string) =>
    request<{ agent: string; engine: string; content: string }>(
      tradeDate
        ? `/agents/daily-review?trade_date=${encodeURIComponent(tradeDate)}`
        : "/agents/daily-review",
      {
        method: "POST",
        token,
      }
    ),

  // Themes / Echelon / Review
  themeAnomalies: (tradeDate: string, kind = "ALL") =>
    request<ThemeWorkspacePayload>(
      `/themes/anomalies?trade_date=${encodeURIComponent(tradeDate)}&kind=${encodeURIComponent(kind)}`
    ),
  echelonBoardLadder: (tradeDate: string) =>
    request<EchelonResponse>(`/echelon/board-ladder?trade_date=${encodeURIComponent(tradeDate)}`),
  auctionJudge: (payload: AuctionJudgeContractRequest) =>
    request<AuctionJudgeContractResponse>("/deduction/auction-judge", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // Auth & Risk Book
  checkUsername: (username: string) =>
    request<{ username: string; available: boolean; valid: boolean; message: string }>(
      `/auth/check-username?username=${encodeURIComponent(username)}`
    ),
  register: (username: string, password: string, displayName?: string) =>
    request<{ access_token: string; user: AuthUser }>("/auth/register", {
      method: "POST",
      body: JSON.stringify({ username, password, display_name: displayName || username }),
    }),
  login: (username: string, password: string) =>
    request<{ access_token: string; user: AuthUser }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  refreshSession: () =>
    request<{ access_token: string; user: AuthUser }>("/auth/refresh", {
      method: "POST",
    }),
  logout: () =>
    request<LogoutContract>("/auth/logout", {
      method: "POST",
    }),
  me: (token?: string | null) => request<{ user: AuthUser }>("/auth/me", { token }),
  getRiskBook: (token: string) => request<RiskBookResponse>("/user/risk-book", { token }),
  saveRiskBook: (
    token: string,
    payload: {
      sop_regime: string;
      sop_theme: string;
      sop_picks: string[];
      slots: PositionSlot[];
      trade_logs: TradeMirrorEntry[];
    }
  ) =>
    request<RiskBookResponse>("/user/risk-book", {
      method: "PUT",
      token,
      body: JSON.stringify(payload),
    }),
  convertSlotToLog: (
    token: string,
    slotIdx: number,
    payload: {
      mode: "A_CORE_PULLBACK" | "B_CHASE_LAGGARD";
      entry_price: number;
      exit_price: number;
      note: string;
      clear_slot: boolean;
    }
  ) =>
    request<RiskBookResponse>(`/user/slots/${slotIdx}/convert-log`, {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    }),

  // Settings (Hidden inside user menu)
  systemStatus: () =>
    request<{
      meoz: { meoz_key_configured: boolean; circuit_open_401: boolean };
      table_counts: Record<string, number>;
    }>("/system/status"),
  triggerSync: (token: string) =>
    request<Record<string, unknown>>("/system/sync", { method: "POST", token }),

  // v5.0 Intelligence: Hot Ranks, LHB Seats, Catalysts, Anomaly Redline & Forum Clips
  intelHotRanks: (source = "ALL", limit = 30) =>
    request<IntelHotRankBoard>(
      `/intel/hot-ranks?source=${encodeURIComponent(source)}&limit=${limit}`
    ),
  intelStockDossier: (symbol: string, token?: string | null) =>
    request<IntelStockDossier>(`/intel/stock/${encodeURIComponent(symbol)}`, { token }),
  intelLhbDaily: (tradeDate?: string, limit = 25) => {
    const qs = new URLSearchParams({ limit: String(limit) });
    if (tradeDate) qs.set("trade_date", tradeDate);
    return request<IntelLhbDailyBoard>(`/intel/lhb/daily?${qs.toString()}`);
  },
  intelNews: (q = "", limit = 25) =>
    request<IntelCatalystNewsItem[]>(
      `/intel/news?q=${encodeURIComponent(q)}&limit=${limit}`
    ),
  intelRefresh: (mode: "intraday" | "postmarket" | "all" = "all", token?: string | null) =>
    request<Record<string, unknown>>("/intel/refresh", {
      method: "POST",
      token,
      body: JSON.stringify({ mode }),
    }),
  intelParseClip: (
    token: string | null,
    payload: {
      source_platform: string;
      author_name: string;
      title?: string;
      raw_text: string;
      image_base64?: string | null;
      trade_date?: string;
    }
  ) =>
    request<IntelClipItem>("/intel/clips/parse", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    }),
  intelListClips: (token?: string | null, params?: { trade_date?: string; author?: string; limit?: number }) => {
    const qs = new URLSearchParams();
    if (params?.trade_date) qs.set("trade_date", params.trade_date);
    if (params?.author) qs.set("author", params.author);
    if (params?.limit) qs.set("limit", String(params.limit));
    const qstr = qs.toString();
    return request<IntelClipItem[]>(`/intel/clips${qstr ? `?${qstr}` : ""}`, { token });
  },
  intelDeleteClip: (token: string | null, clipId: string) =>
    request<{ deleted: boolean; clip_id: string }>(`/intel/clips/${encodeURIComponent(clipId)}`, {
      method: "DELETE",
      token,
    }),
  intelAuthorScorecard: (token?: string | null) =>
    request<IntelAuthorScorecardItem[]>("/intel/authors/scorecard", { token }),

  // v6.0 Creative Analytics: K-Line DNA Markers, Hot-Money Seat Dossier & Blind Trading Drill
  stockKlineMarkers: (symbol: string, range: KlineRange = "1y") =>
    request<KlineMarkersPayload>(
      `/market/kline-markers/${encodeURIComponent(symbol)}?range=${encodeURIComponent(range)}`
    ),
  stockDrillPack: (opts?: { symbol?: string | null; mode?: "random" | "target" }) => {
    const qs = new URLSearchParams();
    qs.set("mode", opts?.mode || "random");
    if (opts?.symbol) qs.set("symbol", opts.symbol);
    return request<DrillPackPayload>(`/market/drill-pack?${qs.toString()}`);
  },
  seatDossier: (trader: string, tradeDate?: string) => {
    const qs = new URLSearchParams({ trader });
    if (tradeDate) qs.set("trade_date", tradeDate);
    return request<SeatDossierPayload>(`/review/seat-dossier?${qs.toString()}`);
  },

  // v7.0 6-Strategy Arena, Multi-Horizon Verification & Self-Evolving Agent
  strategyArena: (strategyId: StrategyId = "first_board_pullback", tradeDate?: string) => {
    const qs = new URLSearchParams({ strategy_id: strategyId });
    if (tradeDate) qs.set("trade_date", tradeDate);
    return request<StrategyArenaPayload>(`/strategy/arena?${qs.toString()}`);
  },
  strategyPerformance: (windowDays = 45, strategyId?: string) => {
    const qs = new URLSearchParams({ window_days: String(windowDays) });
    if (strategyId) qs.set("strategy_id", strategyId);
    return request<StrategyPerformancePayload>(`/strategy/performance?${qs.toString()}`);
  },
  strategyHistory: (params?: {
    strategy_id?: string;
    stage_key?: string;
    outcome_filter?: string;
    days?: number;
    limit?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.strategy_id) qs.set("strategy_id", params.strategy_id);
    if (params?.stage_key) qs.set("stage_key", params.stage_key);
    if (params?.outcome_filter) qs.set("outcome_filter", params.outcome_filter);
    if (params?.days) qs.set("days", String(params.days));
    if (params?.limit) qs.set("limit", String(params.limit));
    return request<{ total: number; items: StrategyHistoryItem[] }>(
      `/strategy/history?${qs.toString()}`
    );
  },
  strategyEvolution: () => request<StrategyEvolutionPayload>("/strategy/evolution"),
  runStrategyEvolution: (
    opts?: { days?: number; force_rescan?: boolean; hydrate_remote?: boolean },
    token?: string | null
  ) =>
    request<Record<string, unknown> & { evolution: StrategyEvolutionPayload }>(
      "/strategy/evolution/run",
      {
        method: "POST",
        token,
        body: JSON.stringify({
          days: opts?.days ?? 45,
          force_rescan: opts?.force_rescan ?? false,
          hydrate_remote: opts?.hydrate_remote ?? true,
          polish_with_llm: true,
        }),
      }
    ),
  actOnEvolutionProposal: (
    proposalId: string,
    action: "adopt" | "shadow" | "dismiss",
    token?: string | null
  ) =>
    request<{ ok: boolean; message: string; evolution: StrategyEvolutionPayload }>(
      `/strategy/evolution/proposals/${encodeURIComponent(proposalId)}/action`,
      {
        method: "POST",
        token,
        body: JSON.stringify({ action }),
      }
    ),
  rollbackStrategyVersion: (versionId: string, token?: string | null) =>
    request<{ ok: boolean; message: string; evolution: StrategyEvolutionPayload }>(
      `/strategy/versions/${encodeURIComponent(versionId)}/rollback`,
      {
        method: "POST",
        token,
      }
    ),
};

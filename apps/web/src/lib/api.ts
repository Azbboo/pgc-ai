import { dayIsValid } from "@/components/theme/discoveryRoute";
import { saveMemberList } from "./memberChanges";
import type { ApiPublicAuthConfigResponse, components as ApiContractComponents } from "@pgc-ai/api-contract";
import { accountApi } from "./accountApi";
import { API_BASE, ApiError, WS_BASE, request } from "./httpClient";
import { echelonApi } from "./echelonApi";
import { researchPoolApi } from "./researchPoolApi";
import { reviewApi } from "./reviewApi";
import type {
  AuctionScanItem,
  AuthUser,
  DailyReviewSummaryPayload,
  DrillPackPayload,
  FirstBoardScreenerItem,
  IndexHistoryPoint,
  IntelAuthorScorecardItem,
  IntelCatalystNewsItem,
  IntelClipItem,
  IntelHotRankBoard,
  IntelLhbDailyBoard,
  IntelStockDossier,
  KlineAdjustMode,
  KlineMarkersPayload,
  KlinePeriod,
  KlineRange,
  LimitRadarItem,
  MarketSearchHit,
  MonitorRule,
  PositionSlot,
  PullbackScreenerItem,
  RiskBookResponse,
  RollingDayPulse,
  ScreenerResponse,
  StrategyArenaPayload,
  StrategyArenaSelectionId,
  StrategyEvolutionPayload,
  StrategyHistoryItem,
  StrategyHistorySummary,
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

export { API_BASE, ApiError, WS_BASE };
export { resolveWsBase, resolveStreamBase } from "./httpClient";

function setCutoff(qs: URLSearchParams, day?: string) {
  if (day === undefined) return;
  if (!dayIsValid(day) || day.startsWith("0000")) throw new Error("截止日期无效");
  qs.set("as_of", day);
}
export const api = {
  health: () => request<HealthContractResponse>("/health"),
  rolling20d: (days = 120) => request<RollingDayPulse[]>(`/overview/rolling20d?days=${days}`),

  dailyReviewSummary: (tradeDate: string, token?: string | null) =>
    request<DailyReviewSummaryPayload>(`/review/daily-summary?trade_date=${encodeURIComponent(tradeDate)}`, {
      token,
    }),

  ...echelonApi,
  ...reviewApi,

  // Full-Market 5,000+ A-Share Lookup & Multi-Period K-Line
  marketSearch: (q: string, limit = 20) =>
    request<MarketSearchHit[]>(`/market/search?q=${encodeURIComponent(q)}&limit=${limit}`),

  syncDirectory: (token: string) =>
    request<{ source: string; count: number; message?: string }>("/market/sync-directory", {
      method: "POST",
      token,
    }),

  kline: (
    symbol: string,
    period: KlinePeriod = "day",
    range: KlineRange = "1y",
    opts?: { refresh?: boolean; adjust?: KlineAdjustMode }
  ) =>
    request<UniversalKlineResponse>(
      `/market/kline/${encodeURIComponent(symbol)}?period=${encodeURIComponent(period)}&range=${encodeURIComponent(range)}&adjust=${encodeURIComponent(
        opts?.adjust ?? "qfq"
      )}${opts?.refresh ? "&refresh=true" : ""}`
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

  ...researchPoolApi,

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
    saveMemberList<WatchlistPayload>("/watchlist", {
      method: "POST",
      token,
      body: JSON.stringify({ symbol, group_name }),
    }),
  removeWatchlist: (token: string, symbol: string) =>
    saveMemberList<WatchlistPayload>(`/watchlist/${encodeURIComponent(symbol)}`, {
      method: "DELETE",
      token,
    }),

  // Real-Time Monitor Rules
  getMonitorRules: (token?: string | null) => request<MonitorRule[]>("/monitor/rules", { token }),
  savePricePair: (
    token: string,
    payload: {
      symbol: string;
      name: string;
      stop: number;
      entry: number;
      source: "pool" | "sandbox";
      pool_id?: string;
      version?: string;
    }
  ) =>
    saveMemberList<{ created: number; rules: MonitorRule[]; watchlist: WatchlistPayload | null }>(
      "/monitor/price-pair",
      { method: "POST", token, body: JSON.stringify(payload) }
    ),
  createMonitorRule: (
    token: string,
    payload: {
      symbol: string;
      name: string;
      rule_type: MonitorRule["rule_type"];
      plan_link?: import("@pgc-ai/api-contract").ApiPlanLink;
      threshold: number;
      note: string;
    }
  ) =>
    saveMemberList<MonitorRule>("/monitor/rules", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    }),
  repriceMonitorRule: (token: string, ruleId: string, previous: number, threshold: number) =>
    saveMemberList<MonitorRule[]>(`/monitor/rules/${encodeURIComponent(ruleId)}/price`, {
      method: "PUT",
      token,
      body: JSON.stringify({ previous, threshold, confirmed: true }),
    }),
  toggleMonitorRule: (token: string, ruleId: string, enabled: boolean) =>
    saveMemberList<MonitorRule[]>(`/monitor/rules/${encodeURIComponent(ruleId)}`, {
      method: "PATCH",
      token,
      body: JSON.stringify({ enabled }),
    }),
  deleteMonitorRule: (token: string, ruleId: string) =>
    saveMemberList<MonitorRule[]>(`/monitor/rules/${encodeURIComponent(ruleId)}`, {
      method: "DELETE",
      token,
    }),

  // Stock AI Agents
  agentConfig: () => request<AgentConfigContract>("/agents/config"),
  updateAgentConfig: (token: string, payload: { base_url?: string; model?: string; api_key?: string }) =>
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
    request<{ agent: string; symbol: string; engine: string; engine_mode?: string; content: string }>("/agents/sentinel-brief", {
      method: "POST",
      token,
      body: JSON.stringify({ symbol, event_text }),
    }),
  dailyReview: (token: string | null, tradeDate?: string) =>
    request<{ agent: string; engine: string; engine_mode?: string; content: string; degraded?: boolean; reason_cn?: string; reason_code?: string; retryable?: boolean; facts_snapshot?: Record<string,unknown> }>(
      tradeDate ? `/agents/daily-review?trade_date=${encodeURIComponent(tradeDate)}` : "/agents/daily-review",
      {
        method: "POST",
        token,
      }
    ),

  // Themes / Deduction
  themeAnomalies: (tradeDate: string, kind = "ALL") =>
    request<ThemeWorkspacePayload>(
      `/themes/anomalies?trade_date=${encodeURIComponent(tradeDate)}&kind=${encodeURIComponent(kind)}`
    ),
  auctionJudge: (payload: AuctionJudgeContractRequest) =>
    request<AuctionJudgeContractResponse>("/deduction/auction-judge", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // Auth & Risk Book
  publicConfig: () =>
    request<ApiPublicAuthConfigResponse>("/auth/public-config", {
      token: null,
      skipAuthRefresh: true,
    }),
  checkUsername: (username: string) =>
    request<{ username: string; available: boolean; valid: boolean; message: string }>(
      `/auth/check-username?username=${encodeURIComponent(username)}`,
      { token: null, skipAuthRefresh: true }
    ),
  register: (username: string, password: string, displayName?: string, inviteCode?: string) =>
    request<{ access_token: string; user: AuthUser }>("/auth/register", {
      method: "POST",
      token: null,
      skipAuthRefresh: true,
      body: JSON.stringify({
        username,
        password,
        display_name: displayName || username,
        ...(inviteCode?.trim() ? { invite_code: inviteCode.trim() } : {}),
      }),
    }),
  login: (username: string, password: string) =>
    request<{ access_token: string; user: AuthUser }>("/auth/login", {
      method: "POST",
      token: null,
      skipAuthRefresh: true,
      body: JSON.stringify({ username, password }),
    }),
  refreshSession: () =>
    request<{ access_token: string; user: AuthUser }>("/auth/refresh", {
      method: "POST",
      token: null,
      skipAuthRefresh: true,
    }),
  logout: () =>
    request<LogoutContract>("/auth/logout", {
      method: "POST",
      skipAuthRefresh: true,
    }),
  me: (token?: string | null) => request<{ user: AuthUser }>("/auth/me", { token }),
  ...accountApi,
  getRiskBook: (token: string) => request<RiskBookResponse>("/user/risk-book", { token }),
  editRiskBook: (token: string, change: import("./bookEdits").BookChange) =>
    request<RiskBookResponse>("/user/risk-book", {
      method: "PATCH",
      token,
      body: JSON.stringify(change),
    }),
  saveRiskBook: (
    token: string,
    payload: {
      revision: number;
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
      expected_symbol: string;
      expected_locked_at: string | null;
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
  triggerSync: (token: string) => request<Record<string, unknown>>("/system/sync", { method: "POST", token }),

  // v5.0 Intelligence: Hot Ranks, LHB Seats, Catalysts, Anomaly Redline & Forum Clips
  intelHotRanks: (source = "ALL", limit = 30) =>
    request<IntelHotRankBoard>(`/intel/hot-ranks?source=${encodeURIComponent(source)}&limit=${limit}`),
  intelStockDossier: (symbol: string, token?: string | null) =>
    request<IntelStockDossier>(`/intel/stock/${encodeURIComponent(symbol)}`, { token }),
  intelLhbDaily: (tradeDate?: string, limit = 25) => {
    const qs = new URLSearchParams({ limit: String(limit) });
    if (tradeDate) qs.set("trade_date", tradeDate);
    return request<IntelLhbDailyBoard>(`/intel/lhb/daily?${qs.toString()}`);
  },
  intelNews: (q = "", limit = 25) =>
    request<IntelCatalystNewsItem[]>(`/intel/news?q=${encodeURIComponent(q)}&limit=${limit}`),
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
      use_model?: boolean;
    }
  ) =>
    request<IntelClipItem>("/intel/clips/parse", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    }),
  intelListClips: (
    token?: string | null,
    params?: { trade_date?: string; author?: string; limit?: number }
  ) => {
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
  // v7.0 Multi-Strategy Arena, Multi-Horizon Verification & Self-Evolving Agent
  strategyArena: (
    strategyId: StrategyArenaSelectionId = "r08_weak_to_strong",
    tradeDate?: string,
    opts?: { refresh?: boolean; sector_code?: string; sector_level?: string }
  ) => {
    const qs = new URLSearchParams({ strategy_id: strategyId });
    if (tradeDate) qs.set("trade_date", tradeDate);
    if (opts?.refresh) qs.set("refresh", "true");
    if (opts?.sector_code) qs.set("sector_code", opts.sector_code);
    if (opts?.sector_level) qs.set("sector_level", opts.sector_level);
    return request<StrategyArenaPayload>(`/strategy/arena?${qs.toString()}`);
  },
  strategyPerformance: (windowDays = 45, strategyId?: string, asOf?: string) => {
    const qs = new URLSearchParams({ window_days: String(windowDays) });
    if (strategyId) qs.set("strategy_id", strategyId);
    setCutoff(qs, asOf);
    return request<StrategyPerformancePayload>(`/strategy/performance?${qs.toString()}`);
  },
  strategyHistory: (params?: {
    as_of?: string;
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
    setCutoff(qs, params?.as_of);
    return request<{ total: number; summary?: StrategyHistorySummary; items: StrategyHistoryItem[] }>(
      `/strategy/history?${qs.toString()}`
    );
  },
  strategyEvolution: () => request<StrategyEvolutionPayload>("/strategy/evolution"),
  runStrategyEvolution: (
    opts?: { days?: number; force_rescan?: boolean; hydrate_remote?: boolean },
    token?: string | null
  ) =>
    request<Record<string, unknown> & { evolution: StrategyEvolutionPayload }>("/strategy/evolution/run", {
      method: "POST",
      token,
      body: JSON.stringify({
        days: opts?.days ?? 45,
        force_rescan: opts?.force_rescan ?? false,
        hydrate_remote: opts?.hydrate_remote ?? true,
        polish_with_llm: false,
      }),
    }),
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
  retireStrategyVersion: (versionId: string, token?: string | null) =>
    request<{ ok: boolean; message: string; evolution: StrategyEvolutionPayload }>(
      `/strategy/versions/${encodeURIComponent(versionId)}/retire`,
      {
        method: "POST",
        token,
      }
    ),
};

import { ApiError, request } from "./httpClient";
import type {
  AuctionLiveFactorsPayload,
  BrokenBoardAuctionPayload,
  DiffusionDeepDiveResponse,
  EmergingSeatItem,
  FocusProgress,
  HardwareAnatomyPayload,
  HotmoneyReviewPayload,
  HoldingsMode,
  HoldingsScope,
  PanoramicTrackDraft,
  PanoramicTrackGenerateResponse,
  PanoramicTrackSaveResponse,
  SeatAliasItem,
  SeatDossierPayload,
  SeatLeaderboardPayload,
  SingleStockHoldingsPayload,
  SingleTraderHoldingsPayload,
  StockHoldingsPayload,
  TraderHoldingsPayload,
} from "@/types/terminal";

/** Generate a strict server-compatible client_request_id ([A-Za-z0-9_-]{1,64}). */
export function generateFocusClientRequestId(): string {
  const rand = Math.random().toString(36).slice(2, 10);
  return `rejudge_${Date.now().toString(36)}_${rand}`.slice(0, 64);
}

/** Map focus AI rejudge API errors to clean Chinese investor-facing notices. */
export function formatFocusAiError(err: unknown): string {
  if (err instanceof ApiError) {
    const clean = (err.message || "").trim();
    if (err.status === 403) return clean && !/^操作失败/.test(clean) ? clean : "仅管理员可发起重新研判";
    if (err.status === 401) return "登录状态已失效，请重新登录";
    if (err.status === 409) return clean && !/^操作失败/.test(clean) ? clean : "该日已有研判任务或收盘首版尚未发布";
    if (err.status === 429) {
      if (clean && !/^操作失败/.test(clean)) return clean;
      return "触发过于频繁或当日额度已达上限，请稍后再试";
    }
    if (err.status === 422) return clean && !/^操作失败/.test(clean) ? clean : "仅支持已收盘且行情完整的交易日";
    if (clean && !/^操作失败/.test(clean)) return clean;
  }
  return "重新研判请求未能完成，请稍后重试";
}

const FOCUS_AI_TERMINAL_STATUSES = new Set(["COMPLETED", "DEGRADED", "BUDGET_CAPPED", "FAILED"]);

function abortError(): Error {
  const err = new Error("aborted");
  err.name = "AbortError";
  return err;
}

function waitAbortable(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(abortError());
      return;
    }
    let timer: ReturnType<typeof setTimeout> | null = null;
    const onAbort = () => {
      if (timer !== null) {
        clearTimeout(timer);
        timer = null;
      }
      reject(abortError());
    };
    signal?.addEventListener("abort", onAbort, { once: true });
    timer = setTimeout(() => {
      timer = null;
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
  });
}

export interface FocusRejudgeRunOptions {
  tradeDate: string;
  getToken: () => string | null | undefined;
  signal?: AbortSignal;
  pollIntervalMs?: number;
  maxPollAttempts?: number;
  onPhase?: (phase: "submitting" | "polling", progress?: FocusProgress) => void;
}

/** Submit a focus-watchlist AI rejudge run (202) and poll until terminal state or abort. */
export async function runFocusAiRejudgeLoop(opts: FocusRejudgeRunOptions): Promise<FocusProgress & { timedOut?: boolean }> {
  const {
    tradeDate,
    getToken,
    signal,
    pollIntervalMs = 2000,
    maxPollAttempts = 45,
    onPhase,
  } = opts;
  if (signal?.aborted) throw abortError();
  onPhase?.("submitting");
  let progress = await reviewApi.triggerFocusAiRejudge(tradeDate, {
    token: getToken(),
    signal,
  });
  let attempts = 0;
  while (!FOCUS_AI_TERMINAL_STATUSES.has(progress.status) && attempts < maxPollAttempts) {
    if (signal?.aborted) throw abortError();
    onPhase?.("polling", progress);
    attempts += 1;
    await waitAbortable(pollIntervalMs, signal);
    if (signal?.aborted) throw abortError();
    progress = await reviewApi.getFocusAiRunStatus(progress.run_id, {
      token: getToken(),
      signal,
    });
  }
  const timedOut = !FOCUS_AI_TERMINAL_STATUSES.has(progress.status);
  return { ...progress, timedOut };
}

/** Post-market review, mainline diffusion map, 09:25 broken-board auction & dynamic panoramic track endpoints. */
export const reviewApi = {
  brokenBoardAuction: (mode: "selected" | "all" = "selected") =>
    request<BrokenBoardAuctionPayload>(`/market/broken-board-auction?mode=${encodeURIComponent(mode)}`),
  auctionLiveFactors: (dragonSymbol?: string | null, coreSymbol?: string | null, day?: string) => {
    if (!day) throw new Error("请选择竞价日");
    const qs = new URLSearchParams();
    qs.set("trade_date", day);
    if (dragonSymbol) qs.set("dragon_symbol", dragonSymbol);
    if (coreSymbol) qs.set("core_symbol", coreSymbol);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<AuctionLiveFactorsPayload>(`/deduction/auction-live-factors${suffix}`);
  },
  diffusionAiDeepdive: (
    token: string,
    themeName: string,
    tradeDate?: string,
    lens: "relative_lag" | "leader_spillover" | "industry_chain" = "relative_lag"
  ) =>
    request<DiffusionDeepDiveResponse>("/review/diffusion-ai-deepdive", {
      method: "POST",
      token,
      body: JSON.stringify({ theme_name: themeName, trade_date: tradeDate, lens }),
    }),
  hotmoneyReview: (tradeDate?: string) =>
    request<HotmoneyReviewPayload>(
      `/review/hotmoney-panoramic${tradeDate ? `?trade_date=${encodeURIComponent(tradeDate)}` : ""}`
    ),
  triggerFocusAiRejudge: (
    tradeDate: string,
    opts?: { token?: string | null; clientRequestId?: string; signal?: AbortSignal }
  ) => {
    const rawId = opts?.clientRequestId?.trim() || generateFocusClientRequestId();
    const clientRequestId = rawId.replace(/[^A-Za-z0-9_-]/g, "").slice(0, 64) || generateFocusClientRequestId();
    return request<FocusProgress>("/review/focus-watchlist/ai-judge", {
      method: "POST",
      token: opts?.token,
      signal: opts?.signal,
      body: JSON.stringify({
        trade_date: tradeDate,
        client_request_id: clientRequestId,
      }),
    });
  },
  getFocusAiRunStatus: (
    runId: string,
    opts?: { token?: string | null; signal?: AbortSignal }
  ) =>
    request<FocusProgress>(`/review/focus-watchlist/ai-judge/${encodeURIComponent(runId)}`, {
      token: opts?.token,
      signal: opts?.signal,
    }),
  seatDossier: (trader: string, tradeDate?: string, days = 30, verifiedOnly = false) => {
    const qs = new URLSearchParams({
      trader,
      days: String(days),
      verified_only: verifiedOnly ? "true" : "false",
    });
    if (tradeDate) qs.set("trade_date", tradeDate);
    return request<SeatDossierPayload>(`/review/seat-dossier?${qs.toString()}`);
  },
  seatLeaderboard: (params?: {
    days?: number;
    groupBy?: "trader" | "branch";
    verifiedOnly?: boolean;
    sortBy?: string;
    search?: string;
    limit?: number;
  }) => {
    const qs = new URLSearchParams();
    qs.set("days", String(params?.days ?? 30));
    qs.set("group_by", params?.groupBy ?? "trader");
    qs.set("verified_only", (params?.verifiedOnly ?? true) ? "true" : "false");
    qs.set("sort_by", params?.sortBy ?? "win_rate");
    if (params?.search) qs.set("search", params.search);
    qs.set("limit", String(params?.limit ?? 60));
    return request<SeatLeaderboardPayload>(`/review/seats/leaderboard?${qs.toString()}`);
  },
  emergingSeats: (days = 30, limit = 30) =>
    request<{ days: number; actual_days: number; items: EmergingSeatItem[]; total: number }>(
      `/review/seats/emerging?days=${days}&limit=${limit}`
    ),
  listSeatAliases: (activeOnly = false) =>
    request<{ aliases: SeatAliasItem[]; total: number }>(
      `/review/seats/aliases?active_only=${activeOnly ? "true" : "false"}`
    ),
  createSeatAlias: (
    token: string,
    payload: {
      seat_pattern: string;
      trader_name: string;
      tier?: "S" | "A" | "B";
      style_tag?: string;
      min_wan?: number;
      typical_wan?: number;
      shared_branch_risk?: boolean;
      note?: string;
    }
  ) =>
    request<SeatAliasItem>("/review/seats/aliases", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    }),
  updateSeatAlias: (
    token: string,
    aliasId: string,
    payload: Partial<{
      seat_pattern: string;
      trader_name: string;
      tier: "S" | "A" | "B";
      style_tag: string;
      shared_branch_risk: boolean;
      is_active: boolean;
      note: string;
    }>
  ) =>
    request<SeatAliasItem>(`/review/seats/aliases/${encodeURIComponent(aliasId)}`, {
      method: "PATCH",
      token,
      body: JSON.stringify(payload),
    }),
  deleteSeatAlias: (token: string, aliasId: string) =>
    request<{ deleted: boolean; alias_id: string }>(`/review/seats/aliases/${encodeURIComponent(aliasId)}`, {
      method: "DELETE",
      token,
    }),
  triggerSeatBackfill: (token: string, days = 60) =>
    request<Record<string, unknown>>(`/review/seats/backfill?days=${days}`, {
      method: "POST",
      token,
    }),
  stockHoldingsRanking: (params?: {
    days?: number;
    scope?: HoldingsScope;
    mode?: HoldingsMode;
    includeSuspectedExit?: boolean;
    search?: string;
    limit?: number;
  }) => {
    const qs = new URLSearchParams();
    qs.set("days", String(params?.days ?? 20));
    qs.set("scope", params?.scope ?? "hotmoney");
    qs.set("mode", params?.mode ?? "calibrated");
    qs.set("include_suspected_exit", params?.includeSuspectedExit ? "true" : "false");
    if (params?.search) qs.set("search", params.search);
    qs.set("limit", String(params?.limit ?? 60));
    return request<StockHoldingsPayload>(`/review/holdings/stocks?${qs.toString()}`);
  },
  traderHoldingsRanking: (params?: {
    days?: number;
    scope?: HoldingsScope;
    mode?: HoldingsMode;
    includeSuspectedExit?: boolean;
    search?: string;
    limit?: number;
  }) => {
    const qs = new URLSearchParams();
    qs.set("days", String(params?.days ?? 20));
    qs.set("scope", params?.scope ?? "hotmoney");
    qs.set("mode", params?.mode ?? "calibrated");
    qs.set("include_suspected_exit", params?.includeSuspectedExit ? "true" : "false");
    if (params?.search) qs.set("search", params.search);
    qs.set("limit", String(params?.limit ?? 60));
    return request<TraderHoldingsPayload>(`/review/holdings/traders?${qs.toString()}`);
  },
  singleStockHoldings: (
    symbol: string,
    days = 20,
    scope: HoldingsScope = "all_active",
    mode: HoldingsMode = "calibrated"
  ) =>
    request<SingleStockHoldingsPayload>(
      `/review/holdings/stock/${encodeURIComponent(symbol)}?days=${days}&scope=${scope}&mode=${mode}`
    ),
  singleTraderHoldings: (
    trader: string,
    days = 20,
    mode: HoldingsMode = "calibrated",
    includeSuspectedExit = true
  ) =>
    request<SingleTraderHoldingsPayload>(
      `/review/holdings/trader?trader=${encodeURIComponent(
        trader
      )}&days=${days}&mode=${mode}&include_suspected_exit=${includeSuspectedExit ? "true" : "false"}`
    ),
  hardwareAnatomy: (params: {
    track?: string | null;
    theme?: string | null;
    tradeDate?: string | null;
    token?: string | null;
  }) => {
    const qs = new URLSearchParams();
    if (params.track) qs.set("track", params.track);
    if (params.theme) qs.set("theme", params.theme);
    if (params.tradeDate) qs.set("trade_date", params.tradeDate);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<HardwareAnatomyPayload>(`/review/hardware-anatomy${suffix}`, {
      token: params.token || undefined,
    });
  },
  generatePanoramicTrack: (
    token: string,
    payload: {
      concept_name: string;
      catalyst_note?: string;
      preferred_kind?: "auto" | "macro_flow" | "geo_map";
      trade_date?: string;
    }
  ) =>
    request<PanoramicTrackGenerateResponse>("/review/panoramic-tracks/generate", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    }),
  savePrivatePanoramicTrack: (token: string, track: PanoramicTrackDraft) =>
    request<PanoramicTrackSaveResponse>("/review/panoramic-tracks", {
      method: "POST",
      token,
      body: JSON.stringify({ track }),
    }),
  deletePrivatePanoramicTrack: (token: string, trackKey: string) =>
    request<{ deleted: boolean; track_key: string }>(
      `/review/panoramic-tracks/${encodeURIComponent(trackKey)}`,
      { method: "DELETE", token }
    ),
  publishPublicPanoramicTrack: (token: string, track: PanoramicTrackDraft) =>
    request<PanoramicTrackSaveResponse>("/review/panoramic-tracks/publish", {
      method: "POST",
      token,
      body: JSON.stringify({ track }),
    }),
  deletePublicPanoramicTrack: (token: string, trackKey: string) =>
    request<{ deleted: boolean; track_key: string }>(
      `/review/panoramic-tracks/public/${encodeURIComponent(trackKey)}`,
      { method: "DELETE", token }
    ),
};

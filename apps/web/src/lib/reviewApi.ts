import { request } from "./httpClient";
import type {
  AuctionLiveFactorsPayload,
  BrokenBoardAuctionPayload,
  DiffusionDeepDiveResponse,
  EmergingSeatItem,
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

/** Post-market review, mainline diffusion map, 09:25 broken-board auction & dynamic panoramic track endpoints. */
export const reviewApi = {
  brokenBoardAuction: (mode: "selected" | "all" = "selected") =>
    request<BrokenBoardAuctionPayload>(
      `/market/broken-board-auction?mode=${encodeURIComponent(mode)}`
    ),
  auctionLiveFactors: (dragonSymbol?: string | null, coreSymbol?: string | null, day?:string) => {
    if (!day) throw new Error("请选择竞价日");
    const qs = new URLSearchParams();
    qs.set("trade_date",day);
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
  seatDossier: (
    trader: string,
    tradeDate?: string,
    days = 30,
    verifiedOnly = false
  ) => {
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
    request<{ deleted: boolean; alias_id: string }>(
      `/review/seats/aliases/${encodeURIComponent(aliasId)}`,
      { method: "DELETE", token }
    ),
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
      )}&days=${days}&mode=${mode}&include_suspected_exit=${
        includeSuspectedExit ? "true" : "false"
      }`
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

import { request } from "./httpClient";
import type {
  AuctionLiveFactorsPayload,
  BrokenBoardAuctionPayload,
  DiffusionDeepDiveResponse,
  HardwareAnatomyPayload,
  HotmoneyReviewPayload,
  PanoramicTrackDraft,
  PanoramicTrackGenerateResponse,
  PanoramicTrackSaveResponse,
  SeatDossierPayload,
} from "@/types/terminal";

/** Post-market review, mainline diffusion map, 09:25 broken-board auction & dynamic panoramic track endpoints. */
export const reviewApi = {
  brokenBoardAuction: (mode: "selected" | "all" = "selected") =>
    request<BrokenBoardAuctionPayload>(
      `/market/broken-board-auction?mode=${encodeURIComponent(mode)}`
    ),
  auctionLiveFactors: (dragonSymbol?: string | null, coreSymbol?: string | null) => {
    const qs = new URLSearchParams();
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
  seatDossier: (trader: string, tradeDate?: string) => {
    const qs = new URLSearchParams({ trader });
    if (tradeDate) qs.set("trade_date", tradeDate);
    return request<SeatDossierPayload>(`/review/seat-dossier?${qs.toString()}`);
  },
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

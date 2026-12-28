import type {
  ApiEmotionMinutePoint,
  ApiEmotionMinuteResponse,
  ApiInteractiveQaItem,
  ApiInteractiveQaSection,
  ApiStockExRightsItem,
  ApiStockExRightsSection,
  ApiStockLiveEnrichmentResponse,
  ApiThemeHotLiveItem,
  ApiThemeHotLiveResponse,
  ApiTop10FloatHolderItem,
  ApiTop10HoldersSection,
} from "@pgc-ai/api-contract";
import { request } from "./httpClient";

export type EnrichmentStatus = NonNullable<ApiStockLiveEnrichmentResponse["holders_status"]>;
export type HolderTag = NonNullable<ApiTop10FloatHolderItem["tag"]>;
export type ExRightsPhase = NonNullable<ApiStockExRightsItem["phase"]>;
export type Top10FloatHolderItem = ApiTop10FloatHolderItem;
export type Top10HoldersSection = ApiTop10HoldersSection;
export type InteractiveQaItem = ApiInteractiveQaItem;
export type InteractiveQaSection = ApiInteractiveQaSection;
export type StockExRightsItem = ApiStockExRightsItem;
export type StockExRightsSection = ApiStockExRightsSection;
export type StockLiveEnrichmentResponse = ApiStockLiveEnrichmentResponse;
export type ThemeHotLiveItem = ApiThemeHotLiveItem;
export type ThemeHotLiveResponse = ApiThemeHotLiveResponse;
export type EmotionMinutePoint = ApiEmotionMinutePoint;
export type EmotionMinuteResponse = ApiEmotionMinuteResponse;

export function stockEnrichmentQueryKey(
  symbol: string,
  asOfDay?: string | null,
  owner?: string | null
) {
  return [
    "market",
    "live-enrichment",
    symbol.trim().toUpperCase(),
    asOfDay || "live",
    owner ?? "guest",
  ] as const;
}

export function themeHotLiveQueryKey(asOfDay?: string | null, owner?: string | null) {
  return ["market", "themes-hot-live", asOfDay || "live", owner ?? "guest"] as const;
}

export function emotionMinuteQueryKey(tradeDate?: string | null, owner?: string | null) {
  return ["market", "emotion-minute", tradeDate || "live", owner ?? "guest"] as const;
}

export function fetchStockLiveEnrichment(
  symbol: string,
  options?: {
    token?: string | null;
    asOf?: string | null;
    qaLimit?: number;
    exLimit?: number;
    signal?: AbortSignal;
  }
): Promise<StockLiveEnrichmentResponse> {
  const qs = new URLSearchParams();
  if (options?.asOf) qs.set("as_of", options.asOf);
  if (options?.qaLimit) qs.set("qa_limit", String(options.qaLimit));
  if (options?.exLimit) qs.set("ex_limit", String(options.exLimit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<StockLiveEnrichmentResponse>(
    `/market/enrichment/${encodeURIComponent(symbol.trim().toUpperCase())}${suffix}`,
    {
      token: options?.token,
      signal: options?.signal,
      skipAuthRefresh: !options?.token,
    }
  );
}

export function fetchThemeHotLive(options?: {
  token?: string | null;
  asOf?: string | null;
  limit?: number;
  signal?: AbortSignal;
}): Promise<ThemeHotLiveResponse> {
  const qs = new URLSearchParams();
  if (options?.asOf) qs.set("as_of", options.asOf);
  if (options?.limit) qs.set("limit", String(options.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<ThemeHotLiveResponse>(`/market/themes/hot-live${suffix}`, {
    token: options?.token,
    signal: options?.signal,
    skipAuthRefresh: !options?.token,
  });
}

export function fetchEmotionMinute(options?: {
  token?: string | null;
  tradeDate?: string | null;
  signal?: AbortSignal;
}): Promise<EmotionMinuteResponse> {
  const qs = new URLSearchParams();
  if (options?.tradeDate) qs.set("trade_date", options.tradeDate);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<EmotionMinuteResponse>(`/market/emotion-minute${suffix}`, {
    token: options?.token,
    signal: options?.signal,
    skipAuthRefresh: !options?.token,
  });
}

import type {
  ApiCapitalFlow5dSummary,
  ApiCapitalFlowDayPoint,
  ApiChipHoldersSummary,
  ApiFundamentalsAnnouncement,
  ApiFundamentalsForecast,
  ApiRiskCheckItem,
  ApiStockFundamentalsResponse,
} from "@pgc-ai/api-contract";
import { request } from "./httpClient";

export type RiskItemStatus = ApiRiskCheckItem["status"];
export type RiskCheckItem = ApiRiskCheckItem;
export type ChipHoldersSummary = ApiChipHoldersSummary;
export type CapitalFlowDayPoint = ApiCapitalFlowDayPoint;
export type CapitalFlow5dSummary = ApiCapitalFlow5dSummary;
export type FundamentalsAnnouncement = ApiFundamentalsAnnouncement;
export type FundamentalsForecast = ApiFundamentalsForecast;
export type StockFundamentalsResponse = ApiStockFundamentalsResponse;

export function fundamentalsQueryKey(
  symbol: string,
  asOfDay?: string | null,
  owner?: string | null
) {
  return [
    "market",
    "fundamentals",
    symbol.trim().toUpperCase(),
    asOfDay || "latest",
    owner ?? "guest",
  ] as const;
}

export function fetchStockFundamentals(
  symbol: string,
  options?: {
    token?: string | null;
    asOf?: string | null;
    signal?: AbortSignal;
  }
): Promise<StockFundamentalsResponse> {
  const qs = new URLSearchParams();
  if (options?.asOf) {
    qs.set("as_of", options.asOf);
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<StockFundamentalsResponse>(
    `/market/fundamentals/${encodeURIComponent(symbol.trim().toUpperCase())}${suffix}`,
    {
      token: options?.token,
      signal: options?.signal,
      skipAuthRefresh: !options?.token,
    }
  );
}

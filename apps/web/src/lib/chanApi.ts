import type { components } from "@pgc-ai/api-contract";
import type { KlineAdjustMode, KlineRange } from "@/types/core";
import { request } from "./httpClient";

export type ChanOverlayResponse = components["schemas"]["ChanOverlayResponse"];
export type ChanChartAnchorItem = components["schemas"]["ChanChartAnchorItem"];
export type ChanSignalItem = components["schemas"]["ChanSignalItem"];
export type ChanPeriod = ChanOverlayResponse["period"];
export type ChanMeta = {
  symbol: string;
  period: ChanPeriod;
  adjustMode: KlineAdjustMode;
  adjApplied?: boolean;
  summaryCn?: string;
};

export function getChanOverlay(
  symbol: string,
  period: ChanPeriod,
  range: KlineRange,
  adjust: KlineAdjustMode,
  asOf?: string,
  refresh?: boolean,
  signal?: AbortSignal
) {
  const query = new URLSearchParams({ period, range, adjust });
  if (asOf) query.set("as_of", asOf);
  else if (refresh === true) query.set("refresh", "true");
  return request<ChanOverlayResponse>(
    `/market/kline/${encodeURIComponent(symbol)}/chan?${query}`,
    signal ? { signal } : undefined
  );
}

export const chanApi = { getChanOverlay };

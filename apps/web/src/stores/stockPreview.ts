import type { MarketMode, QuickViewQueueItem } from "@/types/terminal";
import type { QuickViewQueueContext } from "./slices/navigationSlice";

export const closedPreview = {
  quickViewSymbol: null,
  quickViewQueue: [] as QuickViewQueueItem[],
  quickViewQueueTitle: "",
  quickViewIndex: -1,
  previewOrigin: null,
  quickViewDay: null,
};

export function mainlandSymbol(raw: string) {
  const value = raw.trim().toUpperCase();
  return /^\d{6}\.(SH|SZ|BJ)$/.test(value) ? value : "";
}

export function previewSymbol(raw: string, market: MarketMode) {
  if (market === "CN_A") return mainlandSymbol(raw);
  const value = raw.trim().toUpperCase();
  return /^[A-Z][A-Z0-9.:-]{0,15}$/.test(value) ? value : "";
}

/** A list is captured at the time of the gesture, never inherited from a previous list. */
export function previewList(symbol: string, queue?: QuickViewQueueContext, market: MarketMode = "CN_A") {
  const items: QuickViewQueueItem[] = [];
  const seen = new Set<string>();
  for (const item of queue?.items ?? []) {
    const code = previewSymbol(item.symbol, market);
    if (!code || seen.has(code)) continue;
    seen.add(code);
    items.push({ ...item, symbol: code });
  }
  const index = items.findIndex((s) => s.symbol === symbol);
  return {
    quickViewQueue: index < 0 ? [] : items,
    quickViewIndex: index,
    quickViewQueueTitle: index < 0 ? "" : (queue?.title ?? ""),
  };
}

"use client";

import { useEffect, useRef, useState } from "react";
import type { AuctionStockHistoryPayload } from "@/types/callAuction";
import { useAuthStore } from "@/stores/useAuthStore";
import { onAuctionRevision } from "@/lib/auctionUpdates";
import { callAuctionApi } from "@/lib/callAuctionApi";

interface Detail {
  history: AuctionStockHistoryPayload;
  trace: Record<string, unknown> | null;
}

/** A publication invalidates both parts of an expanded row, including any older request in flight. */
export function observeAuctionDetail(
  day: string, symbol: string | null, cache: Map<string, Detail>,
  display: (key: string, detail: Detail | null, loading: boolean) => void,
) {
  let revision = 0;
  async function refresh() {
    const current = ++revision;
    if (!symbol || !day) return;
    const key = `${day}:${symbol}`;
    const cached = cache.get(key);
    if (cached) return display(key, cached, false);
    display(key, null, true);
    try {
      const [history, trace] = await Promise.all([
        callAuctionApi.getStockAuctionHistory(symbol, { trade_date: day, days: 10 }),
        useAuthStore.getState().accessToken ? callAuctionApi.getAuctionTraceDetail(symbol, day).catch(() => null) : null,
      ]);
      if (current !== revision) return;
      cache.set(key, { history, trace });
      display(key, { history, trace }, false);
    } catch {
      if (current === revision) display(key, null, false);
    }
  }
  const unsubscribe = onAuctionRevision(day, () => {
    cache.clear();
    void refresh();
  });
  void refresh();
  return () => {
    revision++;
    unsubscribe();
  };
}

export function useAuctionDetail(tradeDate: string) {
  const [expandedSym, setExpandedSym] = useState<string | null>(null);
  const cache = useRef(new Map<string, Detail>());
  const [historyMap, setHistoryMap] = useState<Record<string, AuctionStockHistoryPayload>>({});
  const [traceMap, setTraceMap] = useState<Record<string, Record<string, unknown>>>({});
  const [detailLoading, setDetailLoading] = useState<string | null>(null);

  useEffect(() => { cache.current.clear(); }, [tradeDate]);
  useEffect(() => observeAuctionDetail(tradeDate, expandedSym, cache.current, (key, data, loading) => {
    setDetailLoading(loading ? key : null);
    setHistoryMap(data ? { [key]: data.history } : {});
    setTraceMap(data?.trace ? { [key]: data.trace } : {});
  }), [tradeDate, expandedSym]);

  const toggleExpand = (symbol: string) => setExpandedSym((current) => current === symbol ? null : symbol);
  return { expandedSym, historyMap, traceMap, detailLoading, toggleExpand };
}

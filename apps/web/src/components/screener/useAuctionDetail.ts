"use client";
import { useState } from "react";
import type { AuctionStockHistoryPayload } from "@/types/callAuction";
import { useAuthStore } from "@/stores/useAuthStore";
import { callAuctionApi } from "@/lib/callAuctionApi";
export function useAuctionDetail(tradeDate: string) {
  const [expandedSym, setExpandedSym] = useState<string | null>(null);
  const [historyMap, setHistoryMap] = useState<Record<string, AuctionStockHistoryPayload>>({});
  const [traceMap, setTraceMap] = useState<Record<string, Record<string, unknown>>>({});
  const [detailLoading, setDetailLoading] = useState<string | null>(null);

  const toggleExpand = async (symbol: string) => {
    if (expandedSym === symbol) {
      setExpandedSym(null);
      return;
    }
    setExpandedSym(symbol);
    const cacheKey = `${tradeDate}:${symbol}`;
    if (!historyMap[cacheKey]) {
      setDetailLoading(cacheKey);
      try {
        const [histRes, traceRes] = await Promise.all([
          callAuctionApi.getStockAuctionHistory(symbol, { trade_date: tradeDate, days: 10 }),
          useAuthStore.getState().accessToken
            ? callAuctionApi.getAuctionTraceDetail(symbol, tradeDate).catch(() => null)
            : null,
        ]);
        setHistoryMap((prev) => ({ ...prev, [cacheKey]: histRes }));
        if (traceRes) setTraceMap((prev) => ({ ...prev, [cacheKey]: traceRes }));
      } catch {
        // Empty fallback renders gracefully inside detail panel
      } finally {
        setDetailLoading((current) => (current === cacheKey ? null : current));
      }
    }
  };

  return { expandedSym, historyMap, traceMap, detailLoading, toggleExpand };
}

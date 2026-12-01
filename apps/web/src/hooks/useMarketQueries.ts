"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { KlinePeriod, KlineRange } from "@/types/core";

export const marketQueryKeys = {
  rollingDays: (days = 120) => ["market", "rolling20d", days] as const,
  kline: (symbol: string, period: KlinePeriod, range: KlineRange) =>
    ["market", "kline", symbol.toUpperCase(), period, range] as const,
  klineMarkers: (symbol: string, range: KlineRange) =>
    ["market", "kline-markers", symbol.toUpperCase(), range] as const,
  userBundle: (tokenKey: string) => ["user", "session-bundle", tokenKey] as const,
  themeBoard: (tradeDate: string) => ["theme", "radar-board", tradeDate] as const,
  echelon: (tradeDate: string) => ["echelon", "board-ladder", tradeDate] as const,
  dailyReview: (tradeDate: string, tokenKey: string) =>
    ["review", "daily-summary", tradeDate, tokenKey] as const,
};

export function useRollingDaysQuery(days = 120) {
  return useQuery({
    queryKey: marketQueryKeys.rollingDays(days),
    queryFn: () => api.rolling20d(days),
    staleTime: 60_000,
  });
}

export function useUserSessionBundleQuery(accessToken: string | null) {
  return useQuery({
    queryKey: marketQueryKeys.userBundle(accessToken ? accessToken.slice(-12) : "guest"),
    enabled: Boolean(accessToken),
    staleTime: 30_000,
    queryFn: async () => {
      if (!accessToken) {
        throw new Error("missing token");
      }
      const [meRes, riskBook, watchlist, rules, pool] = await Promise.all([
        api.me(accessToken),
        api.getRiskBook(accessToken),
        api.getWatchlist(accessToken),
        api.getMonitorRules(accessToken),
        api.getResearchPool(accessToken),
      ]);
      return { meRes, riskBook, watchlist, rules, pool };
    },
  });
}

export function useKlineQuery(symbol: string, period: KlinePeriod = "day", range: KlineRange = "1y") {
  return useQuery({
    queryKey: marketQueryKeys.kline(symbol, period, range),
    enabled: Boolean(symbol && symbol.trim().length >= 4),
    staleTime: period === "intraday" ? 5_000 : 30_000,
    queryFn: () => api.kline(symbol, period, range),
  });
}

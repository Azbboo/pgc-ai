"use client";

import { useQuery } from "@tanstack/react-query";
import { useAuthStore } from "@/stores/useAuthStore";
import { api } from "@/lib/api";
import type { KlineAdjustMode, KlinePeriod, KlineRange } from "@/types/core";

export const marketQueryKeys = {
  rollingDays: (days = 120) => ["market", "rolling20d", days] as const,
  kline: (symbol: string, period: KlinePeriod, range: KlineRange, adjust: KlineAdjustMode = "qfq") =>
    ["market", "kline", symbol.toUpperCase(), period, range, adjust] as const,
  chanStructure: (symbol: string, period: KlinePeriod, range: KlineRange, adjust: KlineAdjustMode) =>
    ["market", "chan", symbol.toUpperCase(), period, range, adjust] as const,
  klineMarkers: (symbol: string, range: KlineRange) =>
    ["market", "kline-markers", symbol.toUpperCase(), range] as const,
  userBundle: (owner: string) => ["user", "session-bundle", owner] as const,
  themeBoard: (tradeDate: string) => ["theme", "radar-board", tradeDate] as const,
  echelon: (tradeDate: string) => ["echelon", "board-ladder", tradeDate] as const,
  dailyReview: (tradeDate: string, tokenKey: string) =>
    ["review", "daily-summary", tradeDate, tokenKey] as const,
};

export function useRollingDaysQuery(days = 120, enabled = true) {
  return useQuery({
    enabled, queryKey: marketQueryKeys.rollingDays(days),
    queryFn: () => api.rolling20d(days),
    staleTime: 60_000,
  });
}

export function useUserSessionBundleQuery(accessToken: string | null, enabled = true) {
  const owner = useAuthStore(s => enabled ? s.authUser?.user_id : undefined);
  return useQuery({
    queryKey: marketQueryKeys.userBundle(owner ?? "guest"),
    enabled: Boolean(accessToken && owner),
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
      if (owner !== meRes.user.user_id || owner !== riskBook.user_id ||
          useAuthStore.getState().accessToken !== accessToken) throw new Error("账户已切换");
      return { meRes, riskBook, watchlist, rules, pool };
    },
  });
}

export function useKlineQuery(
  symbol: string,
  period: KlinePeriod = "day",
  range: KlineRange = "1y",
  adjust: KlineAdjustMode = "qfq"
) {
  return useQuery({
    queryKey: marketQueryKeys.kline(symbol, period, range, adjust),
    enabled: Boolean(symbol && symbol.trim().length >= 4),
    staleTime: period === "intraday" ? 5_000 : 30_000,
    queryFn: () => api.kline(symbol, period, range, { adjust }),
  });
}

export function useChanOverlayQuery(
  symbol: string, period: KlinePeriod, range: KlineRange, adjust: KlineAdjustMode, enabled: boolean
) {
  return useQuery({
    queryKey: marketQueryKeys.chanStructure(symbol, period, range, adjust),
    enabled: enabled && !!symbol && period !== "intraday",
    queryFn: () => api.getChanOverlay(symbol, period === "intraday" ? "day" : period, range, adjust),
    staleTime: 30_000,
    retry: false,
  });
}

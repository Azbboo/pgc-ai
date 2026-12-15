import { infiniteQueryOptions, queryOptions } from "@tanstack/react-query";
import { exactDay, type readTheme } from "@/components/theme/discoveryRoute";
import { nextOffset } from "@/components/theme/themeDiscovery";
import type { Account, Journal } from "@/components/trade/journal";
import { marketQueryKeys } from "@/hooks/useMarketQueries";
import { api } from "./api";
import { request } from "./httpClient";
import { sectorResonanceApi } from "./sectorResonanceApi";
import { kolApi } from "./kolApi";
import { tradingAgentApi } from "./tradingAgentApi";

export function ladderQuery(day: string, sort: "resonance" | "turnover" = "resonance") {
  const base = marketQueryKeys.echelon(day);
  return queryOptions({
    queryKey: sort === "resonance" ? base : [...base, sort] as const,
    queryFn: async () => exactDay(await api.echelonBoardLadder(day, sort), day),
    staleTime: 30_000,
    retry: false,
  });
}

export function cycleQuery(day: string) {
  return queryOptions({
    queryKey: ["review", "cycle", day] as const,
    queryFn: async () => exactDay(await api.hotmoneyReview(day), day),
    staleTime: 60_000,
    retry: false,
  });
}

export function themeBoardQuery({ dimension, sortBy, track, keyword, day }: ReturnType<typeof readTheme>) {
  return infiniteQueryOptions({
    queryKey: ["theme", "board", dimension, sortBy, track, keyword, day] as const,
    initialPageParam: { offset: 0, trade_date: day || undefined },
    queryFn: async ({ pageParam }) => exactDay(await sectorResonanceApi.getBoard({
      level: dimension, sort_by: sortBy, q: keyword, track, limit: 120, ...pageParam,
    }), pageParam.trade_date),
    getNextPageParam: (page) => {
      const offset = nextOffset(page, page.sectors.length);
      return offset == null ? undefined : { offset, trade_date: page.trade_date };
    },
    staleTime: 60_000,
    retry: false,
  });
}

export function kolRankingsQuery(owner: string | null, token: string | null, days = 3, hideHighRisk = false) {
  return queryOptions({
    queryKey: ["intel", "kol", owner, "rankings", days, hideHighRisk] as const,
    queryFn: () => kolApi.getHotRankings(days, hideHighRisk, owner ? token : null),
    staleTime: 20_000,
    retry: false,
  });
}

export function intelFeedQuery(category: string, q: string) {
  return queryOptions({
    queryKey: ["intel", "feed", category, q] as const,
    queryFn: () => tradingAgentApi.getFeed({ category, q, limit: 50 }),
    staleTime: 20_000,
    retry: false,
  });
}

export function briefingQuery(owner: string | null, token: string | null) {
  return queryOptions({
    queryKey: ["agent", "briefings", owner] as const,
    queryFn: () => tradingAgentApi.getBriefingsLatest(owner ? token : null),
    staleTime: 30_000,
    retry: false,
    refetchOnWindowFocus: false,
  });
}

export function journalQuery(owner: string, token: string, account: Account = "actual", book = "main") {
  return queryOptions({
    queryKey: ["trade-journal", owner, account, book] as const,
    queryFn: ({ signal }) =>
      request<Journal>("/user/trades?account=" + account + "&book_id=" + encodeURIComponent(book), { token, signal }),
    staleTime: 15_000,
    retry: false,
  });
}

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import type { ApiOpeningBook } from "@pgc-ai/api-contract";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { request } from "@/lib/httpClient";
import { api } from "@/lib/api";
import { activePlanSymbols, canComparePlans, openingRefresh, planSymbols } from "./auctionPlan";

export function useAuctionPlan(date: string, historical: boolean, withPool = true) {
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const token = useAuthStore((s) => s.accessToken);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const enabled = Boolean(owner && token && date && !hidden);
  const current = withPool && enabled && canComparePlans(date, historical, hidden);
  const query = useQuery({
    queryKey: ["auction", "before-call", owner, date],
    enabled,
    gcTime: 0,
    retry: false,
    staleTime: 10_000,
    refetchInterval: () => openingRefresh(date, new Date()),
    queryFn: ({ signal }) =>
      request<ApiOpeningBook>("/user/plans/auction?day=" + encodeURIComponent(date), {
        token,
        signal,
        cache: "no-store",
      }),
  });
  // The current pool is a separate hint. It has no point-in-time history.
  const pool = useQuery({
    queryKey: ["auction", "pool", owner, date],
    enabled: current,
    gcTime: 0,
    retry: false,
    staleTime: 30_000,
    queryFn: async () => {
      if (!token) return null;
      const [book, rows] = await Promise.all([api.getRiskBook(token), api.getResearchPool(token)]);
      return book.user_id === owner ? activePlanSymbols(rows, book.slots) : null;
    },
  });
  const book = enabled && !query.isError && query.data?.day === date ? query.data : null;
  const plans = useMemo(() => planSymbols(book), [book]);
  return {
    book,
    plans,
    pool: current && !pool.isError ? (pool.data ?? null) : null,
    loading: enabled && query.isPending,
    error: enabled && query.isError,
    refresh() {
      if (enabled) void query.refetch();
      if (current) void pool.refetch();
    },
  };
}

"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { callAuctionApi } from "@/lib/callAuctionApi";
import { invalidateAuctionQueries, manualAuctionReadback } from "@/lib/auctionUpdates";
import { matrixQuery } from "@/lib/screenerQueries";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { AuctionStrategyFilter } from "@/types/callAuction";
import { useAuctionRefresh } from "./useAuctionRefresh";

export function useAuctionMatrix(
  selectedDate: string,
  selectedSector: string | null,
  strategyFilter: AuctionStrategyFilter
) {
  const pushToast = useTerminalStore((s) => s.pushToast);
  const [runningManual, setRunningManual] = useState(false);
  const client = useQueryClient();
  const query = useQuery({
    ...matrixQuery(selectedDate, strategyFilter, selectedSector),
    placeholderData: keepPreviousData,
  });
  const { refetch, data: matrix, isPlaceholderData: changing } = query;
  const date = selectedDate || matrix?.trade_date;
  const readback = useRef<ReturnType<typeof manualAuctionReadback> | null>(null);
  useEffect(() => () => {
    readback.current?.stop();
    readback.current = null;
  }, [selectedDate, date]);
  const dates = useQuery({
    queryKey: ["auction", "dates", 60],
    queryFn: () => callAuctionApi.getAuctionDates(60),
    staleTime: 30_000,
  });
  const outcomes = useQuery({
    queryKey: ["auction", "outcomes", 30],
    queryFn: () => callAuctionApi.getAuctionOutcomes(30),
    staleTime: 30_000,
    enabled: !selectedDate,
  });
  const sector = useQuery({
    queryKey: ["auction", "sector", selectedSector, date],
    enabled: !!selectedSector && !!date && !changing,
    queryFn: () => callAuctionApi.getSectorAuctionHistory(selectedSector!, { trade_date: date, days: 10 }),
    staleTime: 30_000,
  });
  const published = dates.data?.dates.some((item) => item.trade_date === date && item.is_frozen);
  useEffect(() => {
    if (selectedDate || !date || !matrix?.is_frozen || published) return;
    // Bound recovery if the publication event was missed during a reconnect.
    const timers = [20_000, 50_000].map((delay) => window.setTimeout(() => {
      if (document.visibilityState === "visible") void invalidateAuctionQueries(client, date, true);
    }, delay));
    return () => timers.forEach((timer) => window.clearTimeout(timer));
  }, [client, date, matrix?.is_frozen, published, selectedDate]);
  const { refetch: reloadDates } = dates;
  const refresh = useCallback(async () => {
    const next = await refetch({ cancelRefetch: false });
    if (next.data && (next.data.trade_date !== matrix?.trade_date || next.data.is_frozen !== matrix?.is_frozen)) {
      void reloadDates();
    }
  }, [refetch, reloadDates, matrix?.trade_date, matrix?.is_frozen]);
  useAuctionRefresh(selectedDate, query.isFetching, refresh);

  const fetchMatrix = async () => {
    if (!selectedDate) void outcomes.refetch();
    void dates.refetch();
    const result = await refetch({ cancelRefetch: false });
    if (result.isError) pushToast({ title: "竞价行情暂时无法更新", tone: "danger" });
  };

  const handleManualRun = async () => {
    if (changing || runningManual) return;
    setRunningManual(true);
    readback.current?.stop();
    const request = manualAuctionReadback(client);
    readback.current = request;
    try {
      const res = await callAuctionApi.triggerManualAuctionRun({
        trade_date: selectedDate || undefined,
        is_frozen: true,
        run_dual_ai: true,
      });
      if (readback.current !== request) return;
      const day = typeof res.trade_date === "string" && res.trade_date ? res.trade_date : date;
      await request.refresh(day, res.queued === true);
      if (readback.current !== request) return;
      await client.invalidateQueries({ queryKey: ["auction", "outcomes"] });
      const msg = typeof res?.message === "string" && res.message ? res.message : "已提交竞价核对";
      pushToast({ title: msg, tone: res?.ok ? "success" : "danger" });
    } catch {
      request.stop();
      if (readback.current !== request) return;
      pushToast({ title: "竞价重算失败", description: "请核对交易日和竞价资料", tone: "danger" });
    } finally {
      setRunningManual(false);
    }
  };

  const market = selectedSector
    ? client.getQueryData(matrixQuery(selectedDate, strategyFilter, null).queryKey)
    : matrix;
  return {
    availableDates: dates.data?.dates ?? [],
    latestDate: dates.data?.latest_date ?? "",
    matrix,
    allMarketCount: market?.strategy_counts?.all ?? market?.candidates.length ?? 0,
    outcomes: selectedDate ? null : outcomes.data,
    sectorHistory: sector.data ?? null,
    sectorHistoryLoading: sector.isLoading,
    stale: query.isRefetchError,
    loading: query.isPending,
    fetching: query.isFetching,
    changing,
    runningManual,
    fetchMatrix,
    handleManualRun,
  };
}

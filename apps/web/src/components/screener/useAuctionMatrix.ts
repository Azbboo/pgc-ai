"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { callAuctionApi } from "@/lib/callAuctionApi";
import { invalidateAuctionQueries, manualAuctionReadback } from "@/lib/auctionUpdates";
import { isAuctionMatrixCurrent, matrixQuery, raceWithAbort } from "@/lib/screenerQueries";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { AuctionStrategyFilter } from "@/types/callAuction";
import { shanghaiDay } from "./auctionPlan";
import {
  canRunLiveAuctionActions,
  isValidIsoDay,
  verifyLiveCandidateFromCache,
  verifyLiveMatrixFromCache,
} from "./auctionPresentation";
import { resolveScorerVersion } from "./auctionTableHelpers";
import { useAuctionRefresh } from "./useAuctionRefresh";

export function useAuctionMatrix(
  selectedDate: string,
  selectedSector: string | null,
  strategyFilter: AuctionStrategyFilter
) {
  const pushToast = useTerminalStore((s) => s.pushToast);
  const [runningManual, setRunningManual] = useState(false);
  const client = useQueryClient();
  const baseMatrix = matrixQuery(selectedDate, strategyFilter, selectedSector);
  const query = useQuery({
    ...baseMatrix,
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[2] === selectedDate && isAuctionMatrixCurrent(client, previous, selectedDate)
        ? previous
        : undefined,
  });
  const { refetch, data: matrix, isPlaceholderData: changing } = query;
  const today = shanghaiDay();
  const validMatrixDay = isValidIsoDay(matrix?.trade_date) ? matrix.trade_date : "";
  const date = selectedDate || validMatrixDay;
  const scorerVersion = matrix ? resolveScorerVersion(matrix) : null;
  const hasError = query.isError || query.isRefetchError;
  const isHistorical = Boolean(selectedDate || matrix?.is_historical_replay || (validMatrixDay && validMatrixDay !== today));
  const matrixCurrent = isAuctionMatrixCurrent(client, matrix, selectedDate);
  const liveActionsEnabled = canRunLiveAuctionActions({
    matrix,
    expectedDate: selectedDate || today,
    isHistoricalView: isHistorical,
    isPlaceholderData: changing,
    isError: hasError,
    isCurrent: matrixCurrent,
  });
  const verifyLiveCandidate = useCallback(
    (symbol: string, expected?: { sourceStrategy?: string; anchorPrice?: number | null }) =>
      changing || selectedDate
        ? null
        : verifyLiveCandidateFromCache(client, baseMatrix.queryKey, selectedDate, shanghaiDay(), symbol, expected),
    [baseMatrix.queryKey, changing, client, selectedDate]
  );
  const readback = useRef<ReturnType<typeof manualAuctionReadback> | null>(null);
  const prevVersion = useRef<string | null>(null);
  useEffect(() => () => {
    readback.current?.stop();
    readback.current = null;
  }, [selectedDate, date]);
  useEffect(() => {
    void client.cancelQueries({
      queryKey: ["auction", "matrix"],
      predicate: ({ queryKey }) => queryKey[2] !== selectedDate,
    });
    void client.cancelQueries({
      queryKey: ["auction", "sector"],
      predicate: ({ queryKey }) => queryKey[3] !== (selectedDate || undefined),
    });
  }, [client, selectedDate]);
  useEffect(() => {
    if (prevVersion.current && scorerVersion && prevVersion.current !== scorerVersion) {
      void client.cancelQueries({ queryKey: ["auction", "outcomes"] });
      client.removeQueries({
        queryKey: ["auction", "outcomes"],
        predicate: ({ queryKey }) => queryKey[3] !== scorerVersion,
      });
    }
    if (scorerVersion) prevVersion.current = scorerVersion;
  }, [client, scorerVersion]);
  const dates = useQuery({
    queryKey: ["auction", "dates", 60],
    queryFn: ({ signal }) => raceWithAbort(callAuctionApi.getAuctionDates(60), signal),
    staleTime: 30_000,
  });
  const outcomes = useQuery({
    queryKey: ["auction", "outcomes", 30, scorerVersion ?? "pending"],
    queryFn: ({ signal }) => raceWithAbort(callAuctionApi.getAuctionOutcomes(30), signal),
    staleTime: 30_000,
    enabled: Boolean(matrix && !changing),
  });
  const sector = useQuery({
    queryKey: ["auction", "sector", selectedSector, date],
    enabled: !!selectedSector && !!date && !changing,
    queryFn: ({ signal }) =>
      raceWithAbort(callAuctionApi.getSectorAuctionHistory(selectedSector!, { trade_date: date, days: 10 }), signal),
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
    void outcomes.refetch();
    void dates.refetch();
    const result = await refetch({ cancelRefetch: false });
    if (result.isError) pushToast({ title: "竞价行情暂时无法更新", tone: "danger" });
  };

  const handleManualRun = async () => {
    if (changing || runningManual || hasError || !matrix || !liveActionsEnabled) return;
    const liveMatrix = verifyLiveMatrixFromCache(client, baseMatrix.queryKey, selectedDate, shanghaiDay());
    if (!liveMatrix) return;
    setRunningManual(true);
    readback.current?.stop();
    const request = manualAuctionReadback(client);
    readback.current = request;
    try {
      const res = await callAuctionApi.triggerManualAuctionRun({
        trade_date: liveMatrix.trade_date,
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

  const rawMarket = selectedSector
    ? client.getQueryData(matrixQuery(selectedDate, strategyFilter, null).queryKey)
    : matrix;
  const market =
    rawMarket &&
    (!matrix ||
      (rawMarket.trade_date === matrix.trade_date &&
        resolveScorerVersion(rawMarket) === resolveScorerVersion(matrix)))
      ? rawMarket
      : matrix;
  return {
    availableDates: dates.data?.dates ?? [],
    latestDate: dates.data?.latest_date ?? "",
    matrix,
    scorerVersion: resolveScorerVersion(matrix),
    allMarketCount: market?.strategy_counts?.all ?? market?.candidates.length ?? 0,
    outcomes: changing ? null : (outcomes.data ?? null),
    sectorHistory: sector.data ?? null,
    sectorHistoryLoading: sector.isLoading,
    stale: query.isRefetchError,
    hasError,
    liveActionsEnabled,
    verifyLiveCandidate,
    loading: query.isPending,
    fetching: query.isFetching,
    changing,
    runningManual,
    fetchMatrix,
    handleManualRun,
  };
}

"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { useAuctionRefresh } from "./useAuctionRefresh";
import { callAuctionApi } from "@/lib/callAuctionApi";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type {
  AuctionDateItem,
  AuctionMatrixPayload,
  AuctionOutcomesSummary,
  AuctionSectorHistoryPayload,
  AuctionStrategyFilter,
} from "@/types/callAuction";

export function useAuctionMatrix(
  selectedDate: string,
  selectedSector: string | null,
  strategyFilter: AuctionStrategyFilter
) {
  const pushToast = useTerminalStore((s) => s.pushToast);
  const [availableDates, setAvailableDates] = useState<AuctionDateItem[]>([]);
  const [latestDate, setLatestDate] = useState<string>("");

  const [matrix, setMatrix] = useState<AuctionMatrixPayload | null>(null);
  const [allMarketCount, setAllMarketCount] = useState<number>(0);
  const [outcomes, setOutcomes] = useState<AuctionOutcomesSummary | null>(null);
  const [sectorHistory, setSectorHistory] = useState<AuctionSectorHistoryPayload | null>(null);
  const [sectorHistoryLoading, setSectorHistoryLoading] = useState(false);
  const [stale, setStale] = useState(false);
  const [loading, setLoading] = useState(true);
  const requests = useRef({ sequence: 0 });
  const [runningManual, setRunningManual] = useState(false);

  useEffect(() => {
    let active = true;
    callAuctionApi
      .getAuctionDates(60)
      .then((res) => {
        if (!active) return;
        setAvailableDates(res.dates ?? []);
        setLatestDate(res.latest_date || "");
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [matrix?.trade_date, matrix?.is_frozen]);

  const fetchMatrix = useCallback(
    async (strat: AuctionStrategyFilter, td: string, sec: string | null, silent = false) => {
      const id = ++requests.current.sequence;
      if (!silent) setLoading(true);
      try {
        const [mtx, out] = await Promise.all([
          callAuctionApi.getAuctionMatrix({
            trade_date: td || undefined,
            strategy: strat,
            sector: sec,
            include_preview: !td,
          }),
          silent || td ? null : callAuctionApi.getAuctionOutcomes(30).catch(() => null),
        ]);
        if (requests.current.sequence !== id) return;
        if (td && mtx.trade_date !== td) {
          setMatrix(null);
          return;
        }
        setStale(false);
        setMatrix(mtx);
        if (!sec) {
          setAllMarketCount(mtx.strategy_counts?.all ?? mtx.candidates.length);
        }
        if (!silent) setOutcomes(out);
      } catch {
        if (silent && requests.current.sequence === id) setStale(true);
        if (!silent && requests.current.sequence === id) {
          setMatrix(null);
          pushToast({ title: "竞价行情暂时无法更新", tone: "danger" });
        }
      } finally {
        if (requests.current.sequence === id) setLoading(false);
      }
    },
    [pushToast]
  );

  useEffect(() => {
    const batch = requests.current;
    setStale(false);
    setMatrix(null);
    setOutcomes(null);
    void fetchMatrix(strategyFilter, selectedDate, selectedSector);
    return () => {
      batch.sequence++;
    };
  }, [strategyFilter, selectedDate, selectedSector, fetchMatrix]);

  useAuctionRefresh(
    selectedDate,
    matrix?.trade_date,
    stale,
    loading,
    strategyFilter,
    selectedSector,
    fetchMatrix
  );

  useEffect(() => {
    if (!selectedSector) {
      setSectorHistory(null);
      return;
    }
    let alive = true;
    setSectorHistory(null);
    setSectorHistoryLoading(true);
    callAuctionApi
      .getSectorAuctionHistory(selectedSector, {
        trade_date: selectedDate || matrix?.trade_date || undefined,
        days: 10,
      })
      .then((res) => {
        if (alive) setSectorHistory(res);
      })
      .catch(() => {
        if (alive) setSectorHistory(null);
      })
      .finally(() => {
        if (alive) setSectorHistoryLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [selectedSector, selectedDate, matrix?.trade_date]);

  const handleManualRun = async () => {
    const id = requests.current.sequence;
    setRunningManual(true);
    try {
      const res = await callAuctionApi.triggerManualAuctionRun({
        trade_date: selectedDate || undefined,
        is_frozen: true,
        run_dual_ai: true,
      });
      if (requests.current.sequence === id) await fetchMatrix(strategyFilter, selectedDate, selectedSector);
      const msg = typeof res?.message === "string" && res.message ? res.message : "已提交竞价核对";
      pushToast({ title: msg, tone: res?.ok ? "success" : "danger" });
    } catch {
      pushToast({ title: "竞价重算失败", description: "请核对交易日和竞价资料", tone: "danger" });
    } finally {
      setRunningManual(false);
    }
  };

  return {
    availableDates,
    latestDate,
    matrix,
    allMarketCount,
    setAllMarketCount,
    outcomes,
    sectorHistory,
    sectorHistoryLoading,
    stale,
    loading,
    runningManual,
    fetchMatrix,
    handleManualRun,
  };
}

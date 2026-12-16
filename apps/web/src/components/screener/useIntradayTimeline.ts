"use client";

import { useEffect, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import type { readScreen } from "@/components/theme/discoveryRoute";
import { cnSession } from "@/lib/domesticSession";
import { isAshareIntradayWindow } from "@/lib/klineHelpers";
import { timelineQuery } from "@/lib/screenerQueries";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { TimelineFilter, TimelineSort } from "@/types/terminal";

export type TimelineFilters = { status: TimelineFilter; hideFlash: boolean; sortBy: TimelineSort };
export const defaultFilters: TimelineFilters = { status: "ALL", hideFlash: false, sortBy: "latest_first" };

export function useIntradayTimeline({
  mode, displayMode, day, origin, selectionId, drillSector,
}: ReturnType<typeof readScreen>) {
  const domestic = useTerminalStore((s) => s.marketMode === "CN_A");
  const enabled = domestic && mode === "radar" && displayMode === "timeline";
  const [filters, setFilters] = useState(defaultFilters);
  const query = useQuery({
    ...timelineQuery({
      strategy_id: selectionId,
      trade_date: day || undefined,
      sector_code: drillSector?.code,
      sector_level: drillSector?.level,
      status: filters.status,
      hide_flash: filters.hideFlash,
      sort_by: filters.sortBy,
    }, origin),
    enabled,
    placeholderData: keepPreviousData,
  });
  const { refetch, isFetching } = query;

  useEffect(() => {
    if (!enabled || day || isFetching) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible" && isAshareIntradayWindow()) void refetch();
    }, 20_000);
    return () => window.clearInterval(timer);
  }, [enabled, day, isFetching, refetch]);

  // Keep all-day counts stable during sorting, but never borrow another date or strategy's counts.
  const data = query.data;
  const sameScope = data?.trade_date === (day || origin || cnSession(new Date()).day)
    && data.strategy_id === selectionId && data.sector_scope?.sector_code === drillSector?.code
    && data.sector_scope?.level === drillSector?.level;
  return {
    filters,
    setFilters,
    payload: enabled && (!query.isPlaceholderData || sameScope) ? data : undefined,
    changing: query.isPlaceholderData,
    error: query.isError,
    fetching: enabled && isFetching,
    refetchTimeline: refetch,
  };
}

"use client";

import { useEffect, type Dispatch, type SetStateAction } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { isAshareIntradayWindow } from "@/lib/klineHelpers";
import { arenaQuery, type ArenaSector } from "@/lib/screenerQueries";
import type { StrategyArenaSelectionId } from "@/types/terminal";
import type { ScreenerWorkspaceMode } from "./ScreenerModeBar";

export function useScreenerArena(
  selectionId: StrategyArenaSelectionId,
  drillSector: ArenaSector,
  mode: ScreenerWorkspaceMode,
  setSelectedSyms: Dispatch<SetStateAction<string[]>>,
  day: string,
  origin: string
) {
  const client = useQueryClient();
  const enabled = mode !== "auction";
  const query = useQuery({
    ...arenaQuery(selectionId, drillSector, day, origin),
    enabled,
    placeholderData: keepPreviousData,
  });
  const arena = enabled ? query.data ?? null : null;
  const { refetch, isFetching } = query;
  useEffect(() => {
    setSelectedSyms([]);
  }, [selectionId, day, origin, drillSector?.code, drillSector?.level, enabled, setSelectedSyms]);

  useEffect(() => {
    if (!arena) return;
    setSelectedSyms((current) => current.length
      ? current.filter((sym) => arena.items.some((row) => row.symbol === sym))
      : current);
  }, [arena, setSelectedSyms]);

  useEffect(() => {
    if (day || mode !== "radar" || isFetching) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible" && isAshareIntradayWindow()) void refetch();
    }, 20_000);
    return () => window.clearInterval(timer);
  }, [mode, refetch, isFetching, day]);

  // A forced recalculation differs from an ordinary intraday read, but fills the same cache entry.
  const fetchArena = () => {
    void client.fetchQuery(arenaQuery(selectionId, drillSector, day, origin, true)).catch(() => {
      // The observer exposes this error together with any retained snapshot.
    });
  };

  return {
    arena,
    arenaError: query.error?.message,
    loading: enabled && query.isPending,
    refreshing: enabled && isFetching && !query.isPending,
    changing: enabled && query.isPlaceholderData,
    fetchArena,
  };
}

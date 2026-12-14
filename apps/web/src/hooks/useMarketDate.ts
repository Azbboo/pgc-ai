"use client";

import { setFilters } from "@/components/theme/discoveryRoute";
import { marketDate } from "@/lib/marketDate";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { WorkstationView } from "@/types/core";

export function useMarketDate(view: WorkstationView, search: string) {
  const days = useTerminalStore((s) => s.rollingDays);
  const calendar = useTerminalStore((s) => s.dayIdx);
  const overview = useTerminalStore((s) => (s.watchPanel === "overview" ? s.overviewDay : null));
  const { day, index, source, latest } = marketDate({ view, search, days, calendar, overview });
  function endReview() {
    if (source === "link") setFilters({ day: null, observed: null, cutoff: null, reviewAt: null });
    if (source === "overview") useTerminalStore.setState({ overviewDay: null, mobileWatchPane: "chart" });
    if (source === "calendar" || view === "review") useTerminalStore.getState().setDayIdx(latest);
  }
  return { day, index, endReview };
}

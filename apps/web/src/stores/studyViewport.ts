"use client";

import type { IChartApi, LogicalRange } from "lightweight-charts";
import { snapshotWatch, type WatchSnapshot } from "./watchScenes";
import { useAuthStore, useTerminalStore } from "./useTerminalStore";

type ChartSelection = {
  symbol: string;
  days: string[];
  adjust: string;
  range: string;
  zoom?: LogicalRange | null;
};
let screen: ChartSelection | null = null;
let read = false,
  applied = false;
let live: (() => LogicalRange | null) | undefined;

export function rememberReading() {
  if (useTerminalStore.getState().activeView === "watch" && screen) screen.zoom = live?.() ?? null;
}

export function registerViewport(symbol: string, chart: IChartApi) {
  const measure = () => chart.timeScale().getVisibleLogicalRange();
  const saved = resumeSelection(symbol);
  if (saved?.zoom && saved.zoom.to > saved.zoom.from) {
    chart.timeScale().setVisibleLogicalRange(saved.zoom);
  }
  if (saved) {
    applied = true;
    if (read) screen = null;
  }
  live = measure;
  return () => {
    if (live === measure) live = undefined;
  };
}

export function takeDays(symbol: string) {
  const saved = resumeSelection(symbol);
  if (!saved) return null;
  read = true;
  if (applied) screen = null;
  return saved.days.length ? [...saved.days] : null;
}

function resumeSelection(symbol: string) {
  const state = useTerminalStore.getState();
  if (
    state.activeSymbol === symbol &&
    state.klinePeriod === "day" &&
    state.klineAdjustMode === screen?.adjust &&
    state.klineRange === screen.range &&
    screen.symbol === symbol &&
    !state.hideResearch &&
    !state.hideSymbols &&
    !state.privacyMode
  )
    return screen;
  return null;
}

export function markSelection(symbol: string, days: string[]) {
  const s = useTerminalStore.getState();
  if (!useAuthStore.getState().authUser?.user_id) return;
  read = false;
  applied = false;
  screen = { days, symbol, adjust: s.klineAdjustMode, range: s.klineRange };
}

export type StudyWatch = { chart: WatchSnapshot; viewport: ChartSelection | null };
export function studyWatch(): StudyWatch | undefined {
  const s = useTerminalStore.getState();
  if (s.activeView !== "watch" || s.marketMode !== "CN_A" || s.hideResearch || s.hideSymbols || s.privacyMode)
    return;
  const chart = snapshotWatch(s);
  const viewport =
    s.chartLayoutMode === "single" && s.klinePeriod === "day"
      ? {
          symbol: s.activeSymbol,
          adjust: s.klineAdjustMode,
          range: s.klineRange,
          days: resumeSelection(s.activeSymbol)?.days.slice() ?? [],
          zoom: live?.() ?? null,
        }
      : null;
  return { chart, viewport };
}

/** Restores view preferences only. Quotes, active orders and user permissions stay current. */
export function prepareWatchReturn(origin?: StudyWatch) {
  const s = useTerminalStore.getState();
  if (
    !origin ||
    s.activeView === "watch" ||
    s.marketMode !== "CN_A" ||
    s.hideResearch ||
    s.hideSymbols ||
    s.privacyMode
  )
    return;
  screen = origin.viewport;
  read = false;
  applied = false;
  useTerminalStore.setState({ parkedWatch: origin.chart });
}

useAuthStore.subscribe((s, prev) => {
  if (s.authUser?.user_id !== prev.authUser?.user_id) screen = null;
});

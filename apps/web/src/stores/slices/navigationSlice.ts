import { isLocalDay } from "@/lib/decisionSource";
import { closedPreview, previewSymbol, previewList } from "../stockPreview";
import { distinctQuad, otherStock, replaceCell } from "../compareSymbols";
import { atWatch, changeScene, chartForStock, routeWatch } from "../watchScenes";
import type { StateCreator } from "zustand";
import type {
  ChartLayoutMode,
  QuickViewQueueItem,
  RecentStockEntry,
  RightPaneTab,
  WorkstationView,
} from "@/types/terminal";
import type { TerminalStore } from "../useTerminalStore";
import { upsertRecent } from "./helpers";

export type ReviewLeftTab = "mainline" | "diffusion" | "holdings" | "flow" | "lhb" | "seats" | "noodle";
export type ReviewRightTab = "plan" | "clip" | "auction" | "slots" | "ledger";

export interface QuickViewQueueContext {
  day?: string;
  title: string;
  items: QuickViewQueueItem[];
}

export interface NavigationSlice {
  activeView: WorkstationView;
  previousView: WorkstationView | null;
  quickViewSymbol: string | null;
  previewOrigin: string | null;
  quickViewDay: string | null;
  quickViewQueue: QuickViewQueueItem[];
  quickViewQueueTitle: string;
  quickViewIndex: number;
  recentSymbols: RecentStockEntry[];
  pendingAgentQuestion: string | null;
  questionSymbol: string | null;
  targetThemeQuery: string | null;
  pendingTabSearch: string | null;
  reviewLeftTab: ReviewLeftTab;
  reviewRightTab: ReviewRightTab;

  setActiveView: (v: WorkstationView) => void;
  syncViewFromRoute: (v: WorkstationView) => void;
  setReviewLeftTab: (tab: ReviewLeftTab) => void;
  setReviewRightTab: (tab: ReviewRightTab) => void;
  openQuickView: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
  stepQuickView: (delta: 1 | -1) => void;
  closeQuickView: () => void;
  openFullWatch: (
    symbol?: string,
    opts?: {
      rightTab?: RightPaneTab;
      question?: string;
      layoutMode?: ChartLayoutMode;
      alertPlan?: { id: string; version?: string };
    }
  ) => void;
  openDualCompare: (otherSymbol: string) => void;
  loadIntoQuad: (symbol: string, slotIdx?: number, jumpToQuad?: boolean) => void;
  jumpToThemeSector: (themeName: string) => void;
  consumeTargetThemeQuery: () => void;
  returnToPreviousView: () => void;
  consumePendingAgentQuestion: () => void;
  recordRecentStock: (symbol: string, name?: string) => void;
}

export const createNavigationSlice: StateCreator<TerminalStore, [], [], NavigationSlice> = (set, get) => ({
  activeView: "watch",
  previousView: null,
  ...closedPreview,
  recentSymbols: [],
  pendingAgentQuestion: null,
  questionSymbol: null,
  targetThemeQuery: null,
  pendingTabSearch: null,
  reviewLeftTab: "mainline",
  reviewRightTab: "plan",

  setActiveView: (v) =>
    set((st) => ({
      ...routeWatch(st, v),
      pendingTabSearch: null,
      activeView: v,
      previousView: v === "watch" || v === "theme" ? st.previousView : null,
      ...closedPreview,
      stockContextMenu: null,
      pickMode: null,
    })),

  syncViewFromRoute: (v) => {
    if (get().activeView !== v) get().setActiveView(v);
  },

  setReviewLeftTab: (tab) => set({ reviewLeftTab: tab }),
  setReviewRightTab: (tab) => set({ reviewRightTab: tab }),

  recordRecentStock: (symbol, name) =>
    set((st) => ({
      recentSymbols: upsertRecent(st.recentSymbols, symbol, name),
    })),

  openQuickView: (symbol, queueCtx) => {
    const st = get();
    const clean = previewSymbol(symbol, st.marketMode);
    if (!clean || st.hideSymbols) return;
    const us = st.marketMode === "US";
    if (us && (queueCtx?.day || st.hideResearch || !st.activeView.startsWith("us_"))) return;
    if (queueCtx?.day != null && !isLocalDay(queueCtx.day)) return;
    if (st.hideResearch) {
      if (queueCtx?.day) return;
      st.openFullWatch(clean);
      return;
    }
    const list = previewList(clean, queueCtx, st.marketMode);
    // Highlight the screener row during inspection. A preview must never move
    // the actual chart, change a trading form or rebind a research page.
    set({
      ...list,
      quickViewDay: queueCtx?.day ?? null,
      previewOrigin: st.quickViewSymbol ? st.previewOrigin : st.activeSymbol,
      ...(st.activeView === "screener" ? { activeSymbol: clean } : {}),
      quickViewSymbol: clean,
      recentSymbols: us
        ? st.recentSymbols
        : upsertRecent(st.recentSymbols, clean, list.quickViewQueue[list.quickViewIndex]?.name),
      stockContextMenu: null,
      pickMode: null,
    });
  },

  stepQuickView: (delta) => {
    const st = get();
    const q = st.quickViewQueue;
    if (!st.quickViewSymbol || q.length <= 1) return;
    const curIdx =
      st.quickViewIndex >= 0 ? st.quickViewIndex : q.findIndex((x) => x.symbol === st.quickViewSymbol);
    const baseIdx = curIdx >= 0 ? curIdx : 0;
    const nextIdx = (baseIdx + delta + q.length) % q.length;
    const target = q[nextIdx];
    if (!target) return;
    set({
      ...(st.activeView === "screener" ? { activeSymbol: target.symbol } : {}),
      quickViewSymbol: target.symbol,
      quickViewIndex: nextIdx,
      recentSymbols:
        st.marketMode === "US"
          ? st.recentSymbols
          : upsertRecent(st.recentSymbols, target.symbol, target.name),
      pickMode: null,
    });
  },

  closeQuickView: () =>
    set((st) =>
      !st.quickViewSymbol
        ? st
        : {
            ...closedPreview,
            ...(st.activeView === "screener" && st.previewOrigin && st.activeSymbol === st.quickViewSymbol
              ? { activeSymbol: st.previewOrigin }
              : {}),
          }
    ),

  openFullWatch: (symbol, opts) => {
    const st = get();
    const clean = (symbol || st.activeSymbol).trim().toUpperCase();
    const origin = st.activeView !== "watch" ? st.activeView : st.previousView;
    const needsRightPane = Boolean(opts?.rightTab || opts?.question);
    const base = atWatch(st);
    const chart = chartForStock(base, clean, opts?.layoutMode ?? "single");
    set({
      ...(st.parkedWatch ?? {}),
      ...chart,
      parkedWatch: null,
      ...(opts?.alertPlan
        ? {
            chartPlan: "book:" + opts.alertPlan.id,
            chartAlertVersion: opts.alertPlan.version ?? "",
            klinePeriod: "day" as const,
            klineAdjustMode: "none" as const,
            showRiskSandbox: false,
          }
        : {}),
      activeView: "watch",
      previousView: origin,
      mobileWatchPane: needsRightPane ? "assistant" : "chart",
      rightTab: opts?.rightTab ?? chart.rightTab ?? base.rightTab,
      rightPaneCollapsed: needsRightPane ? false : (chart.rightPaneCollapsed ?? base.rightPaneCollapsed),
      focusMode: needsRightPane ? false : (chart.focusMode ?? base.focusMode),
      questionSymbol: opts?.question ? clean : null,
      pendingAgentQuestion: opts?.question ?? null,
      recentSymbols: upsertRecent(st.recentSymbols, clean),
    });
  },

  openDualCompare: (otherSymbol) => {
    const clean = otherSymbol.trim().toUpperCase();
    if (!clean) return;
    const st = get();
    const origin = st.activeView !== "watch" ? st.activeView : st.previousView;
    const base = atWatch(st);
    const primary = otherStock(clean, [base.activeSymbol, base.compareSymbol, ...base.quadSymbols]);
    set({
      ...(st.parkedWatch ?? {}),
      ...chartForStock(base, primary, "dual"),
      parkedWatch: null,
      activeView: "watch",
      watchPanel: "chart",
      previousView: origin,
      activeSymbol: primary,
      mobileWatchPane: "chart",
      compareSymbol: clean,
      chartLayoutMode: "dual",
      ...closedPreview,
      stockContextMenu: null,
      recentSymbols: upsertRecent(st.recentSymbols, clean),
    });
  },

  loadIntoQuad: (symbol, slotIdx, jumpToQuad = false) => {
    const clean = symbol.trim().toUpperCase();
    if (!clean) return;
    const st = get();
    const base = atWatch(st);
    const scene = jumpToQuad ? changeScene(base, "quad") : {};
    const previous = distinctQuad(scene.quadSymbols ?? base.quadSymbols);
    const focused = scene.activeSymbol ?? base.activeSymbol;
    const slot =
      typeof slotIdx === "number" && Number.isInteger(slotIdx) && slotIdx >= 0 && slotIdx < 4
        ? slotIdx
        : previous.includes(clean)
          ? previous.indexOf(clean)
          : previous.findIndex((s) => s !== focused);
    const next = replaceCell(previous, slot, clean);

    const origin = jumpToQuad && st.activeView !== "watch" ? st.activeView : st.previousView;
    set({
      ...(jumpToQuad ? { ...st.parkedWatch, ...scene, parkedWatch: null } : {}),
      quadSymbols: next,
      ...(jumpToQuad && !next.includes(focused)
        ? { activeSymbol: clean, chartPlan: null, chartAlertVersion: null, mainline: null }
        : {}),
      mobileWatchPane: jumpToQuad ? "chart" : st.mobileWatchPane,
      watchPanel: jumpToQuad ? "chart" : st.watchPanel,
      activeView: jumpToQuad ? "watch" : st.activeView,
      previousView: origin,
      chartLayoutMode: jumpToQuad ? "quad" : st.chartLayoutMode,
      ...(jumpToQuad ? closedPreview : {}),
      stockContextMenu: null,
      recentSymbols: upsertRecent(st.recentSymbols, clean),
    });
  },

  jumpToThemeSector: (themeName) => {
    const q = themeName.trim();
    if (!q) return;
    const st = get();
    const origin = st.activeView !== "theme" ? st.activeView : st.previousView;
    set({
      ...routeWatch(st, "theme"),
      activeView: "theme",
      previousView: origin,
      targetThemeQuery: q,
      ...closedPreview,
      stockContextMenu: null,
    });
  },

  consumeTargetThemeQuery: () => set({ targetThemeQuery: null }),

  returnToPreviousView: () => {
    const prev = get().previousView;
    if (!prev) return;
    set({
      ...routeWatch(get(), prev),
      activeView: prev,
      previousView: null,
      ...closedPreview,
      stockContextMenu: null,
      pickMode: null,
    });
  },

  consumePendingAgentQuestion: () => set({ pendingAgentQuestion: null, questionSymbol: null }),
});

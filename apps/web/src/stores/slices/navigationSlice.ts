import type { StateCreator } from "zustand";
import type {
  ChartLayoutMode,
  QuickViewQueueItem,
  RecentStockEntry,
  RightPaneTab,
  WorkstationView,
} from "@/types/terminal";
import type { TerminalStore } from "../useTerminalStore";
import { DEFAULT_QUAD_SYMBOLS, upsertRecent } from "./helpers";

export type ReviewLeftTab =
  | "mainline"
  | "diffusion"
  | "holdings"
  | "flow"
  | "lhb"
  | "seats"
  | "noodle";
export type ReviewRightTab = "plan" | "clip" | "auction" | "slots" | "ledger";

export interface QuickViewQueueContext {
  title: string;
  items: QuickViewQueueItem[];
}

export interface NavigationSlice {
  activeView: WorkstationView;
  previousView: WorkstationView | null;
  quickViewSymbol: string | null;
  quickViewQueue: QuickViewQueueItem[];
  quickViewQueueTitle: string;
  quickViewIndex: number;
  recentSymbols: RecentStockEntry[];
  pendingAgentQuestion: string | null;
  targetThemeQuery: string | null;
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
    opts?: { rightTab?: RightPaneTab; question?: string; layoutMode?: ChartLayoutMode }
  ) => void;
  openDualCompare: (otherSymbol: string) => void;
  loadIntoQuad: (symbol: string, slotIdx?: number, jumpToQuad?: boolean) => void;
  jumpToThemeSector: (themeName: string) => void;
  consumeTargetThemeQuery: () => void;
  returnToPreviousView: () => void;
  consumePendingAgentQuestion: () => void;
  recordRecentStock: (symbol: string, name?: string) => void;
}

export const createNavigationSlice: StateCreator<TerminalStore, [], [], NavigationSlice> = (
  set,
  get
) => ({
  activeView: "watch",
  previousView: null,
  quickViewSymbol: null,
  quickViewQueue: [],
  quickViewQueueTitle: "",
  quickViewIndex: -1,
  recentSymbols: [],
  pendingAgentQuestion: null,
  targetThemeQuery: null,
  reviewLeftTab: "mainline",
  reviewRightTab: "plan",

  setActiveView: (v) =>
    set((st) => ({
      activeView: v,
      previousView: v === "watch" || v === "theme" ? st.previousView : null,
      quickViewSymbol: null,
      stockContextMenu: null,
      pickMode: null,
    })),

  syncViewFromRoute: (v) =>
    set((st) =>
      st.activeView === v
        ? st
        : {
            activeView: v,
            previousView: v === "watch" || v === "theme" ? st.previousView : null,
            quickViewSymbol: null,
            stockContextMenu: null,
            pickMode: null,
          }
    ),

  setReviewLeftTab: (tab) => set({ reviewLeftTab: tab }),
  setReviewRightTab: (tab) => set({ reviewRightTab: tab }),

  recordRecentStock: (symbol, name) =>
    set((st) => ({
      recentSymbols: upsertRecent(st.recentSymbols, symbol, name),
    })),

  openQuickView: (symbol, queueCtx) => {
    const clean = symbol.trim().toUpperCase();
    if (!clean) return;
    const st = get();
    let nextQueue = st.quickViewQueue;
    let nextTitle = st.quickViewQueueTitle;
    let nextIndex = st.quickViewIndex;
    let matchedName: string | undefined;

    if (queueCtx && queueCtx.items.length > 0) {
      const deduped: QuickViewQueueItem[] = [];
      const seen = new Set<string>();
      for (const item of queueCtx.items) {
        const s = item.symbol.trim().toUpperCase();
        if (!s || seen.has(s)) continue;
        seen.add(s);
        deduped.push({ ...item, symbol: s });
      }
      nextQueue = deduped;
      nextTitle = queueCtx.title;
      nextIndex = deduped.findIndex((x) => x.symbol === clean);
      matchedName = nextIndex >= 0 ? deduped[nextIndex].name : undefined;
    } else {
      const idx = st.quickViewQueue.findIndex((x) => x.symbol === clean);
      if (idx >= 0) {
        nextIndex = idx;
        matchedName = st.quickViewQueue[idx].name;
      } else {
        nextQueue = [];
        nextTitle = "";
        nextIndex = -1;
      }
    }

    set({
      activeSymbol: clean,
      quickViewSymbol: clean,
      quickViewQueue: nextQueue,
      quickViewQueueTitle: nextTitle,
      quickViewIndex: nextIndex,
      recentSymbols: upsertRecent(st.recentSymbols, clean, matchedName),
      stockContextMenu: null,
      pickMode: null,
    });
  },

  stepQuickView: (delta) => {
    const st = get();
    const q = st.quickViewQueue;
    if (!st.quickViewSymbol || q.length <= 1) return;
    const curIdx =
      st.quickViewIndex >= 0
        ? st.quickViewIndex
        : q.findIndex((x) => x.symbol === st.quickViewSymbol);
    const baseIdx = curIdx >= 0 ? curIdx : 0;
    const nextIdx = (baseIdx + delta + q.length) % q.length;
    const target = q[nextIdx];
    if (!target) return;
    set({
      activeSymbol: target.symbol,
      quickViewSymbol: target.symbol,
      quickViewIndex: nextIdx,
      recentSymbols: upsertRecent(st.recentSymbols, target.symbol, target.name),
      pickMode: null,
    });
  },

  closeQuickView: () => set({ quickViewSymbol: null, pickMode: null }),

  openFullWatch: (symbol, opts) => {
    const st = get();
    const clean = (symbol || st.activeSymbol).trim().toUpperCase();
    const origin = st.activeView !== "watch" ? st.activeView : st.previousView;
    const needsRightPane = Boolean(opts?.rightTab || opts?.question);
    set({
      activeSymbol: clean,
      activeView: "watch",
      previousView: origin,
      quickViewSymbol: null,
      stockContextMenu: null,
      pickMode: null,
      chartLayoutMode: opts?.layoutMode ?? st.chartLayoutMode,
      rightTab: opts?.rightTab ?? st.rightTab,
      rightPaneCollapsed: needsRightPane ? false : st.rightPaneCollapsed,
      focusMode: needsRightPane ? false : st.focusMode,
      pendingAgentQuestion: opts?.question ?? st.pendingAgentQuestion,
      recentSymbols: upsertRecent(st.recentSymbols, clean),
    });
  },

  openDualCompare: (otherSymbol) => {
    const clean = otherSymbol.trim().toUpperCase();
    if (!clean) return;
    const st = get();
    const origin = st.activeView !== "watch" ? st.activeView : st.previousView;
    const primary = st.activeSymbol === clean ? st.compareSymbol || "600410.SH" : st.activeSymbol;
    set({
      activeView: "watch",
      previousView: origin,
      activeSymbol: primary,
      compareSymbol: clean,
      chartLayoutMode: "dual",
      quickViewSymbol: null,
      stockContextMenu: null,
      recentSymbols: upsertRecent(st.recentSymbols, clean),
    });
  },

  loadIntoQuad: (symbol, slotIdx, jumpToQuad = false) => {
    const clean = symbol.trim().toUpperCase();
    if (!clean) return;
    const st = get();
    const next = [...st.quadSymbols];
    while (next.length < 4) next.push(DEFAULT_QUAD_SYMBOLS[next.length]);

    if (typeof slotIdx === "number" && slotIdx >= 0 && slotIdx < 4) {
      next[slotIdx] = clean;
    } else {
      const existing = next.indexOf(clean);
      if (existing < 0) {
        const replaceIdx = next.findIndex((s) => s !== st.activeSymbol);
        next[replaceIdx >= 0 ? replaceIdx : 3] = clean;
      }
    }

    const origin = jumpToQuad && st.activeView !== "watch" ? st.activeView : st.previousView;
    set({
      quadSymbols: next,
      activeView: jumpToQuad ? "watch" : st.activeView,
      previousView: origin,
      chartLayoutMode: jumpToQuad ? "quad" : st.chartLayoutMode,
      quickViewSymbol: jumpToQuad ? null : st.quickViewSymbol,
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
      activeView: "theme",
      previousView: origin,
      targetThemeQuery: q,
      quickViewSymbol: null,
      stockContextMenu: null,
    });
  },

  consumeTargetThemeQuery: () => set({ targetThemeQuery: null }),

  returnToPreviousView: () => {
    const prev = get().previousView;
    if (!prev) return;
    set({
      activeView: prev,
      previousView: null,
      quickViewSymbol: null,
      stockContextMenu: null,
      pickMode: null,
    });
  },

  consumePendingAgentQuestion: () => set({ pendingAgentQuestion: null }),
});

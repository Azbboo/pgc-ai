"use client";

import { create } from "zustand";
import { persist, createJSONStorage } from "zustand/middleware";
import type { ChanChartAnchorItem, ChanMeta } from "@/lib/chanApi";
import { useAuthStore } from "./useAuthStore";
import { resolveSafeLocalStorage, useTerminalStore } from "./useTerminalStore";

export const defaultChanLayers = { strokes: true, pivots: true, signals: true, fractals: false };
export type ChanLayers = typeof defaultChanLayers;
export type ChanFocusTarget = {
  id: number;
  symbol: string;
  period: ChanMeta["period"];
  adjust: ChanMeta["adjustMode"];
  adjApplied?: boolean;
  kind: ChanChartAnchorItem["kind"];
  startDate: string;
  endDate: string;
  priceLow: number;
  priceHigh: number;
  labelCn: string;
  signalId: string | null;
};

type State = {
  layers: ChanLayers;
  toggleLayer: (key: keyof ChanLayers) => void;
  autoDismissedSession: boolean;
  focusTarget: ChanFocusTarget | null;
  aiChanContext: ChanMeta | null;
  setAiChanContext: (meta: ChanMeta | null) => void;
  enableChanAuto: () => void;
  toggleChanManual: (next: boolean) => void;
  focusChanAnchor: (anchor: ChanChartAnchorItem & ChanMeta, opts?: { navigate?: boolean }) => void;
};

let nextId = 0;
export const useChanOverlayStore = create<State>()(
  persist(
    (set, get) => ({
      layers: defaultChanLayers,
      toggleLayer: key => set(s => ({ layers: { ...s.layers, [key]: !s.layers[key] } })),
      autoDismissedSession: false,
      focusTarget: null,
      aiChanContext: null,
      setAiChanContext: aiChanContext => set({ aiChanContext }),
      enableChanAuto: () => {
        const terminal = useTerminalStore.getState();
        if (!terminal.showChan && !get().autoDismissedSession) terminal.setShowChan(true);
      },
      toggleChanManual: next => {
        useTerminalStore.getState().setShowChan(next);
        set({ autoDismissedSession: !next, focusTarget: null });
      },
      focusChanAnchor: (anchor, opts) => {
        const { symbol, period, adjustMode, adjApplied } = anchor;
        const desk = useTerminalStore.getState();
        if (opts?.navigate || symbol !== desk.activeSymbol || desk.chartLayoutMode !== "single" ||
            desk.watchPanel !== "chart" || desk.mobileWatchPane !== "chart") {
          desk.openFullWatch(symbol, { layoutMode: "single" });
        }
        desk.setKlinePeriod(period);
        desk.setKlineAdjustMode(adjustMode);
        desk.setShowChan(true);
        const key = anchor.kind === "signal" ? "signals" : anchor.kind === "pivot" ? "pivots" : "strokes";
        set(s => ({
          layers: { ...s.layers, [key]: true },
          autoDismissedSession: false,
          aiChanContext: { symbol, period, adjustMode, adjApplied },
          focusTarget: {
            id: ++nextId, symbol, period, adjust: adjustMode, adjApplied, kind: anchor.kind,
            startDate: anchor.start_date, endDate: anchor.end_date, priceLow: anchor.price_low,
            priceHigh: anchor.price_high, labelCn: anchor.label_cn, signalId: anchor.signal_id,
          },
        }));
      },
    }),
    { name: "pgc-chan-layers", storage: createJSONStorage(resolveSafeLocalStorage), partialize: ({ layers }) => ({ layers }) }
  )
);

useAuthStore.subscribe((state, prev) => {
  if (state.generation !== prev.generation) {
    useChanOverlayStore.setState({ aiChanContext: null, focusTarget: null, autoDismissedSession: false });
  }
});

useTerminalStore.subscribe(s => {
  const target = useChanOverlayStore.getState().focusTarget;
  if (target && (!s.showChan || s.activeSymbol !== target.symbol ||
      s.klinePeriod !== target.period || s.klineAdjustMode !== target.adjust)) {
    useChanOverlayStore.setState({ focusTarget: null });
  }
});

// Expire even if the chart is still loading, misaligned, or never mounted.
let expiry: ReturnType<typeof setTimeout> | undefined;
useChanOverlayStore.subscribe(({ focusTarget }, prev) => {
  if (focusTarget === prev.focusTarget) return;
  clearTimeout(expiry);
  expiry = focusTarget ? setTimeout(() => {
    if (useChanOverlayStore.getState().focusTarget === focusTarget) useChanOverlayStore.setState({ focusTarget: null });
  }, 4000) : undefined;
});

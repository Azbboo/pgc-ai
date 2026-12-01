"use client";

import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";
import { createLayoutSlice, type LayoutSlice } from "./slices/layoutSlice";
import {
  createNavigationSlice,
  type NavigationSlice,
  type QuickViewQueueContext,
  type ReviewLeftTab,
  type ReviewRightTab,
} from "./slices/navigationSlice";
import { createWorkstationSlice, type WorkstationSlice } from "./slices/workstationSlice";
import { useAuthStore } from "./useAuthStore";
import { useRealtimeTickStore, type TickFlashInfo } from "./useRealtimeTickStore";

export type { QuickViewQueueContext, ReviewLeftTab, ReviewRightTab, TickFlashInfo };
export { useAuthStore, useRealtimeTickStore };

export type TerminalStore = NavigationSlice & LayoutSlice & WorkstationSlice;

/**
 * Primary UI & workstation state store composed from focused slices.
 * - Real-time WS ticks live in `useRealtimeTickStore` (isolated high-frequency updates).
 * - Auth identity lives in `useAuthStore` (strictly in-memory; persisted via HttpOnly cookie).
 */
export const useTerminalStore = create<TerminalStore>()(
  persist(
    (...args) => ({
      ...createNavigationSlice(...args),
      ...createLayoutSlice(...args),
      ...createWorkstationSlice(...args),
    }),
    {
      name: "pgc-ai-workstation-v4",
      storage: createJSONStorage(() => localStorage),
      partialize: (s) => ({
        opticTheme: s.opticTheme,
        visualStyle: s.visualStyle,
        klinePeriod: s.klinePeriod,
        klineRange: s.klineRange,
        subIndicator: s.subIndicator,
        showMA: s.showMA,
        showChip: s.showChip,
        showBoll: s.showBoll,
        showKlineMarkers: s.showKlineMarkers,
        sandboxCapitalWan: s.sandboxCapitalWan,
        sandboxRiskPct: s.sandboxRiskPct,
        leftPaneWidth: s.leftPaneWidth,
        rightPaneWidth: s.rightPaneWidth,
        reviewRightWidth: s.reviewRightWidth,
        quadSymbols: s.quadSymbols,
        compareSymbol: s.compareSymbol,
        recentSymbols: s.recentSymbols,
        activeSymbol: s.activeSymbol,
      }),
    }
  )
);

/** Atomically clear auth session, user-scoped portfolio state, and live monitor rule alerts. */
export function performLocalLogout(): void {
  useAuthStore.getState().clearAuth();
  useTerminalStore.getState().resetUserPortfolio();
  useRealtimeTickStore.getState().clearRuleAlerts();
}

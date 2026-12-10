"use client";

import { create } from "zustand";
import { createJSONStorage, persist, type StateStorage } from "zustand/middleware";
import { registerSessionHandlers } from "@/lib/httpClient";
import { createLayoutSlice, type LayoutSlice } from "./slices/layoutSlice";
import {
  createNavigationSlice,
  type NavigationSlice,
  type QuickViewQueueContext,
  type ReviewLeftTab,
  type ReviewRightTab,
} from "./slices/navigationSlice";
import {
  createUsOptionsSlice,
  type UsCycleFilter,
  type UsKlinePeriod,
  type UsLabDraftState,
  type UsOptionsSlice,
  type UsRightTab,
} from "./slices/usOptionsSlice";
import { createWorkstationSlice, type WorkstationSlice } from "./slices/workstationSlice";
import {
  hasSessionHint,
  PGC_SESSION_HINT_KEY,
  setSessionHint,
  useAuthStore,
} from "./useAuthStore";
import {
  useRealtimeTickStore,
  type TickFlashInfo,
  type UsDelayMeta,
  type UsRuleAlertItem,
  type UsSessionStatus,
} from "./useRealtimeTickStore";

export type {
  QuickViewQueueContext,
  ReviewLeftTab,
  ReviewRightTab,
  TickFlashInfo,
  UsCycleFilter,
  UsDelayMeta,
  UsKlinePeriod,
  UsLabDraftState,
  UsRightTab,
  UsRuleAlertItem,
  UsSessionStatus,
};
export {
  hasSessionHint,
  PGC_SESSION_HINT_KEY,
  setSessionHint,
  useAuthStore,
  useRealtimeTickStore,
};

export type TerminalStore = NavigationSlice & LayoutSlice & WorkstationSlice & UsOptionsSlice;

const noopStorage: StateStorage = {
  getItem: () => null,
  setItem: () => {},
  removeItem: () => {},
};

function resolveSafeLocalStorage(): StateStorage {
  if (typeof window === "undefined") return noopStorage;
  try {
    const ls = window.localStorage;
    if (ls && typeof ls.getItem === "function" && typeof ls.setItem === "function") {
      return ls;
    }
  } catch {
    // ignore restricted storage
  }
  return noopStorage;
}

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
      ...createUsOptionsSlice(...args),
    }),
    {
      name: "pgc-ai-workstation-v4",
      storage: createJSONStorage(() => resolveSafeLocalStorage()),
      partialize: (s) => ({
        marketMode: s.marketMode,
        colorScheme: s.colorScheme,
        opticTheme: s.opticTheme,
        visualStyle: s.visualStyle,
        klinePeriod: s.klinePeriod,
        klineRange: s.klineRange,
        klineAdjustMode: s.klineAdjustMode,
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
        navRailExpanded: s.navRailExpanded,
        onboardingDismissed: s.onboardingDismissed,
        quadSymbols: s.quadSymbols,
        compareSymbol: s.compareSymbol,
        recentSymbols: s.recentSymbols,
        activeSymbol: s.activeSymbol,
        usSelectedSymbol: s.usSelectedSymbol,
      }),
      onRehydrateStorage: () => (state) => {
        if (state && state.klinePeriod === "intraday") {
          state.setKlinePeriod("day");
        }
      },
    }
  )
);

/** Atomically clear auth session, user-scoped portfolio state, and live monitor rule alerts. */
export function performLocalLogout(): void {
  useAuthStore.getState().clearAuth();
  useTerminalStore.getState().resetUserPortfolio();
  useTerminalStore.getState().resetUsUserPortfolio();
  useRealtimeTickStore.getState().clearRuleAlerts();
  useRealtimeTickStore.getState().clearUsRuleAlerts();
}

registerSessionHandlers(performLocalLogout);

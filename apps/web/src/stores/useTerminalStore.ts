"use client";

import { closedPreview } from "@/stores/stockPreview";
import { isDarkTheme, isLightTheme, parseOpticTheme } from "@/lib/themeRegistry";
import { chainLayout } from "@/lib/usChainLayout";
import { create } from "zustand";
import { useBarrageStore } from "./useBarrageStore";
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
import { hasSessionHint, PGC_SESSION_HINT_KEY, setSessionHint, useAuthStore } from "./useAuthStore";
import {
  useRealtimeTickStore,
  type TickFlashInfo,
  type UsDelayMeta,
  type UsRuleAlertItem,
  type UsSessionStatus,
} from "./useRealtimeTickStore";

export type { NavMode } from "./slices/layoutSlice";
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
export { hasSessionHint, PGC_SESSION_HINT_KEY, setSessionHint, useAuthStore, useRealtimeTickStore };

export type TerminalStore = NavigationSlice & LayoutSlice & WorkstationSlice & UsOptionsSlice;

const noopStorage: StateStorage = {
  getItem: () => null,
  setItem: () => {},
  removeItem: () => {},
};

export function resolveSafeLocalStorage(): StateStorage {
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
        lastDarkTheme: s.lastDarkTheme,
        lastLightTheme: s.lastLightTheme,
        followSystem: s.followSystem,
        storedLayout: s.storedLayout,
        quoteColumns: s.quoteColumns,
        deskStart: s.deskStart,
        density: s.density,
        fontLevel: s.fontLevel,
        preferredChatModel: s.preferredChatModel,
        preferredChatModelOwner: s.preferredChatModelOwner,
        privacyMode: s.privacyMode,
        hideIdentity: s.hideIdentity,
        hideSymbols: s.hideSymbols,
        hideResearch: s.hideResearch,
        professional: s.professional,
        visualStyle: s.visualStyle,
        klinePeriod: s.klinePeriod,
        klineRange: s.klineRange,
        klineAdjustMode: s.klineAdjustMode,
        subIndicator: s.subIndicator,
        showChan: s.showChan,
        showMA: s.showMA,
        showChip: s.showChip,
        showBoll: s.showBoll,
        showKlineMarkers: s.showKlineMarkers,
        tacticalAutoHud: s.tacticalAutoHud,
        sandboxCapitalWan: s.sandboxCapitalWan,
        sandboxRiskPct: s.sandboxRiskPct,
        leftPaneWidth: s.leftPaneWidth,
        rightPaneWidth: s.rightPaneWidth,
        reviewRightWidth: s.reviewRightWidth,
        navMode: s.navMode,
        navRailExpanded: s.navRailExpanded,
        onboardingDismissed: s.onboardingDismissed,
        quadSymbols: s.quadSymbols,
        compareSymbol: s.compareSymbol,
        recentSymbols: s.recentSymbols,
        activeSymbol: s.activeSymbol,
        ...chainLayout(s),
        usSelectedSymbol: s.usSelectedSymbol,
      }),
      onRehydrateStorage: () => (state) => {
        if (!state) return;
        // Older snapshots only saved the current theme. Migrate both remembered
        // choices independently so a light session preserves its previous dark skin.
        const current = parseOpticTheme(state.opticTheme);
        const dark = isDarkTheme(current) ? current : parseOpticTheme(state.lastDarkTheme);
        const light = isLightTheme(current) ? current : parseOpticTheme(state.lastLightTheme);
        state.opticTheme = current ?? "midnight";
        state.lastDarkTheme = isDarkTheme(dark) ? dark : "midnight";
        state.lastLightTheme = isLightTheme(light) ? light : "daylight";
        state.visualStyle = "precision";
        state.followSystem = state.followSystem === true;
        if (state.navMode !== "classic") state.navMode = "flight";
        Object.assign(state, chainLayout(state));
        if (state.klinePeriod === "intraday") {
          state.setKlinePeriod("day");
        }
      },
    }
  )
);

// Scene changes and sheet restores can switch stocks without calling selectStock.
useTerminalStore.subscribe(({ tacticalSeed, activeSymbol, chartPlan, clearTacticalSeed }) => {
  if (tacticalSeed && (tacticalSeed.symbol !== activeSymbol || chartPlan !== "draft")) clearTacticalSeed();
});

/** Atomically clear auth session, user-scoped portfolio state, and live monitor rule alerts. */
export function performLocalLogout(): void {
  const signedIn = !!useAuthStore.getState().authUser;
  useAuthStore.getState().clearAuth();
  if (!signedIn) resetPersonalState();
}

// A refreshed session or a second sign-in can change the account without a logout click.
useAuthStore.subscribe((next, prev) => {
  if (prev.authUser && prev.authUser.user_id !== next.authUser?.user_id) {
    resetPersonalState(prev.authUser.user_id);
  }
});

function resetPersonalState(owner?: string) {
  useBarrageStore.getState().resetSession();
  if (owner) {
    const keys = [
      "pgc_screener_pinned_strategies:v2:" + owner,
      "pgc-group:CN_A:" + owner,
      "pgc-group:US:" + owner,
    ];
    for (const storage of ["localStorage", "sessionStorage"] as const) {
      try {
        for (const key of keys) globalThis[storage]?.removeItem(key);
      } catch {
        // A restricted storage area must not prevent clearing the other area or memory.
      }
    }
  }
  const defaults = useTerminalStore.getInitialState();
  useTerminalStore.setState({
    preferredChatModel: "auto",
    preferredChatModelOwner: "",
    privacyMode: defaults.privacyMode,
    hideIdentity: defaults.hideIdentity,
    hideSymbols: defaults.hideSymbols,
    hideResearch: defaults.hideResearch,
    storedLayout: defaults.storedLayout,
    deskStart: defaults.deskStart,
    quoteColumns: defaults.quoteColumns,
    windowGroup: "off",
    waitingSymbol: null,
    planDraft: null,
    tacticalMutedSymbol: null,
    tacticalSeed: null,
    quickFillOpen: false,
    activeSymbol: defaults.activeSymbol,
    recentSymbols: [],
    quadSymbols: defaults.quadSymbols,
    compareSymbol: defaults.compareSymbol,
    usSelectedSymbol: defaults.usSelectedSymbol,
    sandboxCapitalWan: defaults.sandboxCapitalWan,
    sandboxRiskPct: defaults.sandboxRiskPct,
    ...closedPreview,
    stockContextMenu: null,
    pickMode: null,
    pendingTabSearch: null,
    watchPanel: "chart",
  });
  useTerminalStore.getState().resetUserPortfolio();
  useTerminalStore.getState().resetUsUserPortfolio();
  useRealtimeTickStore.setState({
    sentinelPushes: [],
    liveFlashes: [],
    liveTicks: {},
    tickFlash: {},
    usTicks: {},
    usTickFlash: {},
    usFlowEvents: [],
  });
  useRealtimeTickStore.getState().clearRuleAlerts();
  useRealtimeTickStore.getState().clearUsRuleAlerts();
}

registerSessionHandlers(performLocalLogout);

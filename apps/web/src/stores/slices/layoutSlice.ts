import { useAuthStore } from "../useAuthStore";
import { closedPreview } from "@/stores/stockPreview";
import { distinctQuad, replaceCell } from "../compareSymbols";
import { atWatch, changeScene, chartForStock } from "../watchScenes";
import { roundedTacticalDraft, type TacticalSeed } from "@/components/workstation/tacticalModel";
import { validTicker } from "@/lib/routes";
import type { DeskStart } from "@/components/workstation/dayBrief";
import type { LayoutPreferences, QuoteColumns } from "../layoutPreferences";
import type { StateCreator } from "zustand";
import type {
  ChartLayoutMode,
  ColorScheme,
  EmotionStageKey,
  MarketMode,
  OpticTheme,
  RollingDayPulse,
  StockContextMenuState,
  ToastNotice,
  VisualStyle,
} from "@/types/terminal";
import type { TerminalStore } from "../useTerminalStore";
import { DEFAULT_QUAD_SYMBOLS, deriveMoodFromDay, upsertRecent } from "./helpers";

export type NotificationDrawerTab = "alerts" | "follows" | "announcements";

export interface GuestAuthGateState {
  reason: string;
  tab: "login" | "register";
}

export type WatchPane = "list" | "chart" | "assistant";
export type NavMode = "flight" | "classic";

export interface LayoutSlice {
  watchPanel: "chart" | "overview";
  deskStart: DeskStart;
  lockedCopilotSymbol: string | null;
  followSystem: boolean;
  storedLayout: LayoutPreferences | null;
  quoteColumns: QuoteColumns;
  privacyMode: boolean;
  hideIdentity: boolean;
  hideSymbols: boolean;
  hideResearch: boolean;
  professional: boolean;
  windowGroup: "off" | "amber" | "sky" | "violet";
  waitingSymbol: string | null;
  togglePrivacyMode: () => void;
  density: "compact" | "standard" | "relaxed";
  fontLevel: "small" | "normal" | "large";
  mobileWatchPane: WatchPane;
  setMobileWatchPane: (pane: WatchPane) => void;
  marketMode: MarketMode;
  colorScheme: ColorScheme;
  opticTheme: OpticTheme;
  visualStyle: VisualStyle;
  marketMoodStage: EmotionStageKey;
  rollingDays: RollingDayPulse[];
  dayIdx: number;

  chartLayoutMode: ChartLayoutMode;
  quadSymbols: string[];
  compareSymbol: string;
  leftPaneCollapsed: boolean;
  rightPaneCollapsed: boolean;
  reviewRightCollapsed: boolean;
  leftPaneWidth: number;
  rightPaneWidth: number;
  reviewRightWidth: number;
  focusMode: boolean;
  navMode: NavMode;
  navRailExpanded: boolean;

  quickFillOpen: boolean;
  commandPaletteOpen: boolean;
  shortcutsHelpOpen: boolean;
  settingsModalOpen: boolean;
  guestAuthGate: GuestAuthGateState | null;
  notificationDrawerOpen: boolean;
  notificationDrawerTab: NotificationDrawerTab;
  onboardingDismissed: boolean;
  stockContextMenu: StockContextMenuState | null;
  planDraft: { symbol: string; owner: string } | null;
  showKlineMarkers: boolean;
  tacticalAutoHud: boolean;
  tacticalMutedSymbol: string | null;
  tacticalSeed: TacticalSeed | null;
  openTacticalSeed: (seed: Omit<TacticalSeed, "id"> & { navigate?: boolean }) => void;
  clearTacticalSeed: () => void;
  setTacticalAutoHud: (on: boolean) => void;
  toggleTacticalAutoHud: () => void;
  setTacticalMutedSymbol: (symbol: string | null) => void;
  showRiskSandbox: boolean;
  sandboxCapitalWan: number;
  sandboxRiskPct: number;
  drillModalOpen: boolean;
  drillMode: "random" | "target";
  drillSymbol: string | null;
  seatDossierTrader: string | null;
  miniDockOverride: "auto" | "expanded" | "collapsed";
  toasts: ToastNotice[];

  setMarketMode: (mode: MarketMode) => void;
  setColorScheme: (scheme: ColorScheme) => void;
  toggleColorScheme: () => void;
  setOpticTheme: (theme: OpticTheme) => void;
  toggleOpticTheme: () => void;
  toggleVisualStyle: () => void;
  setVisualStyle: (style: VisualStyle) => void;
  setMarketMoodStage: (stage: EmotionStageKey) => void;
  setRollingDays: (days: RollingDayPulse[]) => void;
  setDayIdx: (idx: number) => void;

  setChartLayoutMode: (mode: ChartLayoutMode) => void;
  setQuadSymbols: (symbols: string[]) => void;
  setQuadSlot: (slotIdx: number, symbol: string) => void;
  setCompareSymbol: (symbol: string) => void;
  toggleLeftPane: () => void;
  toggleRightPane: () => void;
  toggleReviewRight: () => void;
  setLeftPaneWidth: (w: number) => void;
  setRightPaneWidth: (w: number) => void;
  setReviewRightWidth: (w: number) => void;
  resetPaneWidths: (target?: "left" | "right" | "review" | "all") => void;
  toggleFocusMode: () => void;
  setFocusMode: (on: boolean) => void;
  setNavMode: (mode: NavMode) => void;
  toggleNavMode: () => void;
  toggleNavRail: () => void;
  setNavRailExpanded: (expanded: boolean) => void;

  setQuickFillOpen: (open: boolean) => void;
  setCommandPaletteOpen: (open: boolean) => void;
  setShortcutsHelpOpen: (open: boolean) => void;
  setSettingsModalOpen: (open: boolean) => void;
  openGuestAuthGate: (reason: string, tab?: "login" | "register") => void;
  closeGuestAuthGate: () => void;
  openNotificationDrawer: (tab?: NotificationDrawerTab) => void;
  closeNotificationDrawer: () => void;
  setNotificationDrawerTab: (tab: NotificationDrawerTab) => void;
  dismissOnboarding: () => void;
  openStockContextMenu: (ctx: StockContextMenuState) => void;
  closeStockContextMenu: () => void;
  toggleKlineMarkers: () => void;
  toggleRiskSandbox: () => void;
  setShowRiskSandbox: (on: boolean) => void;
  setSandboxConfig: (patch: { capitalWan?: number; riskPct?: number }) => void;
  openDrillModal: (opts?: { symbol?: string | null; mode?: "random" | "target" }) => void;
  closeDrillModal: () => void;
  openSeatDossier: (traderName: string) => void;
  closeSeatDossier: () => void;
  setMiniDockOverride: (mode: "auto" | "expanded" | "collapsed") => void;
  closeAllModals: () => void;
  pushToast: (toast: Omit<ToastNotice, "id">) => void;
  dismissToast: (id: string) => void;
}

export const createLayoutSlice: StateCreator<TerminalStore, [], [], LayoutSlice> = (set, get) => ({
  watchPanel: "chart",
  deskStart: "chart",
  lockedCopilotSymbol: null,
  followSystem: false,
  storedLayout: null,
  quoteColumns: {},
  privacyMode: false,
  hideIdentity: false,
  hideSymbols: false,
  hideResearch: false,
  professional: false,
  windowGroup: "off",
  waitingSymbol: null,
  togglePrivacyMode: () => set((s) => ({ privacyMode: !s.privacyMode })),
  density: "standard",
  fontLevel: "normal",
  mobileWatchPane: "chart",
  setMobileWatchPane: (mobileWatchPane) => set({ mobileWatchPane }),
  marketMode: "CN_A",
  colorScheme: "red-up",
  opticTheme: "midnight",
  visualStyle: "precision",
  marketMoodStage: "start",
  rollingDays: [],
  dayIdx: 19,

  chartLayoutMode: "single",
  quadSymbols: DEFAULT_QUAD_SYMBOLS,
  compareSymbol: "300502.SZ",
  leftPaneCollapsed: false,
  rightPaneCollapsed: false,
  reviewRightCollapsed: false,
  leftPaneWidth: 300,
  rightPaneWidth: 348,
  reviewRightWidth: 480,
  focusMode: false,
  navMode: "flight",
  navRailExpanded: false,

  quickFillOpen: false,
  commandPaletteOpen: false,
  shortcutsHelpOpen: false,
  settingsModalOpen: false,
  guestAuthGate: null,
  notificationDrawerOpen: false,
  notificationDrawerTab: "alerts",
  onboardingDismissed: false,
  stockContextMenu: null,
  planDraft: null,
  showKlineMarkers: false,
  tacticalAutoHud: true,
  tacticalMutedSymbol: null,
  tacticalSeed: null,
  clearTacticalSeed: () => set({ tacticalSeed: null }),
  openTacticalSeed: (seed) => {
    const st = get();
    const symbol = seed.symbol.trim().toUpperCase();
    if (st.privacyMode || st.hideSymbols || st.hideResearch || !validTicker(symbol, "CN_A")) return;
    const levels = roundedTacticalDraft(seed);
    if (!levels) return;
    const id = Math.max(Date.now(), (st.tacticalSeed?.id ?? 0) + 1);
    const jump = seed.navigate !== false && st.activeView !== "watch";
    set({
      ...(jump ? st.parkedWatch : {}),
      ...chartForStock(jump ? atWatch(st) : st, symbol, "single"),
      ...(jump ? { activeView: "watch", previousView: st.activeView, parkedWatch: null, pendingTabSearch: null } : {}),
      marketMode: "CN_A", watchPanel: "chart", mobileWatchPane: "chart", chartLayoutMode: "single",
      klinePeriod: "day", klineAdjustMode: "none", pickMode: null,
      tacticalMutedSymbol: null, chartPlan: "draft", chartAlertVersion: null,
      tacticalSeed: { id, symbol, sourceLabel: seed.sourceLabel, ...levels },
      customPricesSymbol: symbol, customTrigPrice: levels.high, customStopPrice: levels.stop,
      customTargetPrice: levels.target, customPricesPinned: false, customPoolId: null,
      recentSymbols: upsertRecent(st.recentSymbols, symbol),
    });
  },
  setTacticalAutoHud: (tacticalAutoHud) => set({ tacticalAutoHud }),
  toggleTacticalAutoHud: () => set((s) => ({ tacticalAutoHud: !s.tacticalAutoHud })),
  setTacticalMutedSymbol: (tacticalMutedSymbol) => set({ tacticalMutedSymbol }),
  showRiskSandbox: false,
  sandboxCapitalWan: 50,
  sandboxRiskPct: 2.0,
  drillModalOpen: false,
  drillMode: "random",
  drillSymbol: null,
  seatDossierTrader: null,
  miniDockOverride: "auto",
  toasts: [],

  setMarketMode: (mode) =>
    set((s) =>
      mode === s.marketMode
        ? s
        : {
            marketMode: mode,
            ...closedPreview,
            stockContextMenu: null,
            waitingSymbol: null,
          }
    ),

  setColorScheme: (scheme) => {
    if (typeof document !== "undefined") {
      document.documentElement.setAttribute("data-color-scheme", scheme);
    }
    set({ colorScheme: scheme });
  },

  toggleColorScheme: () => {
    const next: ColorScheme = get().colorScheme === "red-up" ? "green-up" : "red-up";
    if (typeof document !== "undefined") {
      document.documentElement.setAttribute("data-color-scheme", next);
    }
    set({ colorScheme: next });
  },

  setOpticTheme: (theme) => {
    if (typeof document !== "undefined") {
      document.documentElement.setAttribute("data-optic", theme);
    }
    set({ opticTheme: theme, followSystem: false });
  },

  toggleOpticTheme: () => {
    const next: OpticTheme = get().opticTheme !== "daylight" ? "daylight" : "midnight";
    if (typeof document !== "undefined") {
      document.documentElement.setAttribute("data-optic", next);
    }
    set({ opticTheme: next, followSystem: false });
  },

  toggleVisualStyle: () => {
    const next: VisualStyle = get().visualStyle === "precision" ? "frosted" : "precision";
    if (typeof document !== "undefined") {
      document.documentElement.setAttribute("data-style", next);
    }
    set({ visualStyle: next });
  },

  setVisualStyle: (style) => {
    if (typeof document !== "undefined") {
      document.documentElement.setAttribute("data-style", style);
    }
    set({ visualStyle: style });
  },

  setMarketMoodStage: (stage) => {
    if (typeof document !== "undefined") {
      document.documentElement.setAttribute("data-mood", stage);
    }
    set({ marketMoodStage: stage });
  },

  setRollingDays: (days) =>
    set((st) => {
      const clampedIdx = days.length > 0 ? Math.min(st.dayIdx, days.length - 1) : 0;
      const mood = deriveMoodFromDay(days[clampedIdx]);
      if (typeof document !== "undefined") {
        document.documentElement.setAttribute("data-mood", mood);
      }
      return {
        rollingDays: days,
        dayIdx: clampedIdx,
        marketMoodStage: mood,
      };
    }),

  setDayIdx: (idx) => {
    const days = get().rollingDays;
    const maxIdx = Math.max(0, days.length - 1);
    const clamped = Math.max(0, Math.min(maxIdx, idx));
    const mood = deriveMoodFromDay(days[clamped]);
    if (typeof document !== "undefined") {
      document.documentElement.setAttribute("data-mood", mood);
    }
    set({ dayIdx: clamped, marketMoodStage: mood });
  },

  setChartLayoutMode: (mode) => set((st) => changeScene(st, mode)),
  setQuadSymbols: (symbols) =>
    set((st) => {
      const quadSymbols = distinctQuad(symbols, st.quadSymbols);
      const active = st.chartLayoutMode === "quad" && !quadSymbols.includes(st.activeSymbol);
      return {
        quadSymbols,
        ...(active
          ? {
              activeSymbol: quadSymbols[0],
              chartPlan: null,
              chartAlertVersion: null,
              mainline: null,
              pickMode: null,
            }
          : {}),
      };
    }),
  setQuadSlot: (slotIdx, symbol) => {
    const clean = symbol.trim().toUpperCase();
    if (!clean || !Number.isInteger(slotIdx) || slotIdx < 0 || slotIdx > 3) return;
    set((st) => {
      const quadSymbols = replaceCell(st.quadSymbols, slotIdx, clean);
      const active =
        st.chartLayoutMode === "quad" &&
        st.quadSymbols[slotIdx] === st.activeSymbol &&
        clean !== st.activeSymbol;
      return {
        quadSymbols,
        ...(active
          ? { activeSymbol: clean, chartPlan: null, chartAlertVersion: null, mainline: null, pickMode: null }
          : {}),
      };
    });
  },
  setCompareSymbol: (symbol) => {
    const clean = symbol.trim().toUpperCase();
    const st = get();
    if (!clean) return;
    if (st.chartLayoutMode === "dual" && clean === st.activeSymbol) st.selectStock(st.compareSymbol, false);
    else set({ compareSymbol: clean });
  },

  toggleLeftPane: () => set((st) => ({ leftPaneCollapsed: !st.leftPaneCollapsed, focusMode: false })),
  toggleRightPane: () => set((st) => ({ rightPaneCollapsed: !st.rightPaneCollapsed, focusMode: false })),
  toggleReviewRight: () => set((st) => ({ reviewRightCollapsed: !st.reviewRightCollapsed })),
  setLeftPaneWidth: (w) => set({ leftPaneWidth: Math.round(Math.max(220, Math.min(390, w))) }),
  setRightPaneWidth: (w) => set({ rightPaneWidth: Math.round(Math.max(296, Math.min(490, w))) }),
  setReviewRightWidth: (w) => set({ reviewRightWidth: Math.round(Math.max(360, Math.min(640, w))) }),
  resetPaneWidths: (target = "all") =>
    set((st) => ({
      leftPaneWidth: target === "all" || target === "left" ? 300 : st.leftPaneWidth,
      rightPaneWidth: target === "all" || target === "right" ? 348 : st.rightPaneWidth,
      reviewRightWidth: target === "all" || target === "review" ? 480 : st.reviewRightWidth,
    })),
  toggleFocusMode: () =>
    set((st) => {
      const next = !st.focusMode;
      return {
        focusMode: next,
        leftPaneCollapsed: next,
        rightPaneCollapsed: next,
      };
    }),
  setFocusMode: (on) =>
    set({
      focusMode: on,
      leftPaneCollapsed: on,
      rightPaneCollapsed: on,
    }),
  setNavMode: (navMode) => set({ navMode }),
  toggleNavMode: () => set((st) => ({ navMode: st.navMode === "flight" ? "classic" : "flight" })),
  toggleNavRail: () => set((st) => ({ navRailExpanded: !st.navRailExpanded })),
  setNavRailExpanded: (expanded) => set({ navRailExpanded: expanded }),

  setQuickFillOpen: (open) => {
    if (!open) return set({ quickFillOpen: false });
    const state = get();
    if (state.marketMode !== "CN_A" || state.privacyMode || state.hideSymbols || state.hideResearch) return;
    const { authUser, accessToken } = useAuthStore.getState();
    if (!authUser || !accessToken) return state.openGuestAuthGate("登录后可随时记录实盘或模拟成交");
    set({ quickFillOpen: true, stockContextMenu: null });
  },
  setCommandPaletteOpen: (open) => set({ commandPaletteOpen: open, stockContextMenu: null }),
  setShortcutsHelpOpen: (open) => set({ shortcutsHelpOpen: open, stockContextMenu: null }),
  setSettingsModalOpen: (open) => set({ settingsModalOpen: open }),
  openGuestAuthGate: (reason, tab = "login") =>
    set({
      guestAuthGate: { reason: reason.trim() || "登录后即可同步个人自选、作战池与盯盘提醒", tab },
      stockContextMenu: null,
    }),
  closeGuestAuthGate: () => set({ guestAuthGate: null }),
  openNotificationDrawer: (tab) =>
    set((st) => ({
      notificationDrawerOpen: true,
      notificationDrawerTab: tab ?? st.notificationDrawerTab,
      stockContextMenu: null,
    })),
  closeNotificationDrawer: () => set({ notificationDrawerOpen: false }),
  setNotificationDrawerTab: (tab) => set({ notificationDrawerTab: tab }),
  dismissOnboarding: () => set({ onboardingDismissed: true }),
  openStockContextMenu: (ctx) => set({ stockContextMenu: ctx }),
  closeStockContextMenu: () => set({ stockContextMenu: null }),
  toggleKlineMarkers: () => set((st) => ({ showKlineMarkers: !st.showKlineMarkers })),
  toggleRiskSandbox: () => set((st) => ({ showRiskSandbox: !st.showRiskSandbox })),
  setShowRiskSandbox: (on) => set({ showRiskSandbox: on }),
  setSandboxConfig: (patch) =>
    set((st) => ({
      sandboxCapitalWan:
        patch.capitalWan !== undefined && patch.capitalWan > 0 && patch.capitalWan <= 1e6
          ? patch.capitalWan
          : st.sandboxCapitalWan,
      sandboxRiskPct:
        patch.riskPct !== undefined && patch.riskPct > 0 && patch.riskPct <= 100
          ? patch.riskPct
          : st.sandboxRiskPct,
    })),
  openDrillModal: (opts) =>
    set({
      drillModalOpen: true,
      drillMode: opts?.mode ?? (opts?.symbol ? "target" : "random"),
      drillSymbol: opts?.symbol ? opts.symbol.trim().toUpperCase() : null,
      commandPaletteOpen: false,
      stockContextMenu: null,
    }),
  closeDrillModal: () => set({ drillModalOpen: false }),
  openSeatDossier: (traderName) => {
    const clean = traderName.trim();
    if (!clean) return;
    set({ seatDossierTrader: clean, stockContextMenu: null });
  },
  closeSeatDossier: () => set({ seatDossierTrader: null }),
  setMiniDockOverride: (mode) => set({ miniDockOverride: mode }),
  closeAllModals: () =>
    set({
      stockContextMenu: null,
      commandPaletteOpen: false,
      shortcutsHelpOpen: false,
      settingsModalOpen: false,
      guestAuthGate: null,
      notificationDrawerOpen: false,
      drillModalOpen: false,
      seatDossierTrader: null,
      ...closedPreview,
      pickMode: null,
    }),

  pushToast: (toast) => {
    const id = `t-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
    set((st) => {
      if (st.hideSymbols || st.hideResearch) return st;
      // Keep one lightweight acknowledgement. A save never evicts an unresolved risk warning.
      const compact = toast.tone === "success" && !toast.description;
      const list = st.toasts.filter((t) => t.tone !== "success" || t.description);
      return { toasts: [...list.slice(compact ? -4 : -3), { ...toast, id }] };
    });
  },
  dismissToast: (id) => set((st) => ({ toasts: st.toasts.filter((t) => t.id !== id) })),
});

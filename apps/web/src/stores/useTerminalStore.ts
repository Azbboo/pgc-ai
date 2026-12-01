"use client";

import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";
import type {
  AgentChatMessage,
  AuthUser,
  ChartLayoutMode,
  EmotionStageKey,
  FlashEvent,
  FlashFilter,
  KlinePeriod,
  KlineRange,
  LeftPaneTab,
  LiveTick,
  MonitorRule,
  OpticTheme,
  PositionSlot,
  QuickViewQueueItem,
  RecentStockEntry,
  ResearchPoolItem,
  RightPaneTab,
  RiskBookResponse,
  RollingDayPulse,
  RuleAlertItem,
  ScenarioKey,
  SentinelPushItem,
  StockContextMenuState,
  StreamMode,
  SubIndicator,
  ToastNotice,
  TradeMirrorEntry,
  VisualStyle,
  WatchlistItem,
  WorkstationView,
} from "@/types/terminal";

const EMPTY_SLOTS: PositionSlot[] = Array.from({ length: 5 }, (_, idx) => ({
  slot_idx: idx,
  symbol: "",
  name: "",
  theme: "",
  trig: 0,
  stop: 0,
  target: 0,
  planned_pct: 0,
  note: "",
  status: "EMPTY",
  track_signal: "EMPTY",
}));

const DEFAULT_QUAD_SYMBOLS = ["600410.SH", "300502.SZ", "688256.SH", "002261.SZ"];

export type ReviewLeftTab = "mainline" | "flow" | "lhb" | "noodle";
export type ReviewRightTab = "plan" | "clip" | "auction" | "slots" | "ledger";

export interface TickFlashInfo {
  dir: "up" | "down";
  seq: number;
}

export interface QuickViewQueueContext {
  title: string;
  items: QuickViewQueueItem[];
}

function deriveMoodFromDay(day?: RollingDayPulse): EmotionStageKey {
  if (!day) return "start";
  if (day.temp >= 78) return "climax";
  if (day.temp >= 64) return "ferment";
  if (day.temp >= 50) return "start";
  if (day.temp >= 38) return "diverge";
  if (day.temp >= 24) return "ebb";
  return "ice";
}

function upsertRecent(
  prev: RecentStockEntry[],
  symbol: string,
  name?: string
): RecentStockEntry[] {
  const clean = symbol.trim().toUpperCase();
  if (!clean) return prev;
  const existing = prev.find((x) => x.symbol === clean);
  const resolvedName = name || existing?.name;
  const filtered = prev.filter((x) => x.symbol !== clean);
  return [{ symbol: clean, name: resolvedName }, ...filtered].slice(0, 8);
}

export interface TerminalStore {
  // Primary Workstation Views & Navigation History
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

  // Dual Visual Skin, Theme & Ambient Market Mood
  opticTheme: OpticTheme;
  visualStyle: VisualStyle;
  marketMoodStage: EmotionStageKey;
  rollingDays: RollingDayPulse[];
  dayIdx: number;

  // Layout Ergonomics: Multi-Chart Dragon Monitor & Collapsible/Resizable Panes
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

  // Command Palette, Context Menu, Shortcuts Help & v6 Creative Overlays
  commandPaletteOpen: boolean;
  shortcutsHelpOpen: boolean;
  stockContextMenu: StockContextMenuState | null;
  showKlineMarkers: boolean;
  showRiskSandbox: boolean;
  sandboxCapitalWan: number;
  sandboxRiskPct: number;
  drillModalOpen: boolean;
  drillMode: "random" | "target";
  drillSymbol: string | null;
  seatDossierTrader: string | null;
  miniDockOverride: "auto" | "expanded" | "collapsed";

  // Real-time stream & Alerts
  streamMode: StreamMode;
  wsConnected: boolean;
  sessionLabel: string;
  liveTicks: Record<string, LiveTick>;
  tickFlash: Record<string, TickFlashInfo>;
  liveFlashes: FlashEvent[];
  sentinelPushes: SentinelPushItem[];
  ruleAlerts: RuleAlertItem[];

  // 3-Pane Trading Workstation State
  leftTab: LeftPaneTab;
  rightTab: RightPaneTab;
  activeSymbol: string;
  klinePeriod: KlinePeriod;
  klineRange: KlineRange;
  subIndicator: SubIndicator;
  showMA: boolean;
  showChip: boolean;
  showBoll: boolean;
  pickMode: "trig" | "stop" | null;
  customTrigPrice: number;
  customStopPrice: number;
  customTargetPrice: number;

  // Watchlist, Research Pool & Monitor Rules
  watchlistGroups: string[];
  watchlistItems: WatchlistItem[];
  researchPool: ResearchPoolItem[];
  monitorRules: MonitorRule[];

  // AI Copilot Thread
  agentMessages: AgentChatMessage[];

  // Secondary Views State
  flashFilter: FlashFilter;
  activeThemeId: string;
  echelonMode: "FUNNEL" | "TODAY" | "EVO";
  sopRegime: string;
  sopTheme: string;
  sopPicks: string[];
  activeScenario: ScenarioKey;
  slots: PositionSlot[];
  tradeLogs: TradeMirrorEntry[];

  // Auth & Modals
  authUser: AuthUser | null;
  accessToken: string | null;
  settingsModalOpen: boolean;
  toasts: ToastNotice[];

  // Actions
  setActiveView: (v: WorkstationView) => void;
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

  setCommandPaletteOpen: (open: boolean) => void;
  setShortcutsHelpOpen: (open: boolean) => void;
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

  setStreamMode: (mode: StreamMode) => void;
  setWsStatus: (connected: boolean, sessionLabel?: string) => void;
  applyLiveTicks: (ticks: LiveTick[]) => void;
  pushLiveFlash: (ev: FlashEvent) => void;
  pushSentinel: (item: SentinelPushItem) => void;
  pushRuleAlert: (alert: RuleAlertItem) => void;
  clearRuleAlerts: () => void;

  setLeftTab: (tab: LeftPaneTab) => void;
  setRightTab: (tab: RightPaneTab) => void;
  selectStock: (symbol: string, jumpToWatch?: boolean, queueCtx?: QuickViewQueueContext) => void;
  setKlinePeriod: (p: KlinePeriod) => void;
  setKlineRange: (r: KlineRange) => void;
  setSubIndicator: (s: SubIndicator) => void;
  toggleMA: () => void;
  toggleChip: () => void;
  toggleBoll: () => void;
  setPickMode: (m: "trig" | "stop" | null) => void;
  setCustomPrices: (p: { trig?: number; stop?: number; target?: number }) => void;

  setWatchlist: (groups: string[], items: WatchlistItem[]) => void;
  setResearchPool: (pool: ResearchPoolItem[]) => void;
  setMonitorRules: (rules: MonitorRule[]) => void;

  appendAgentMessage: (msg: AgentChatMessage) => void;
  updateAgentMessage: (id: string, content: string) => void;
  clearAgentMessages: () => void;
  syncPriceRulerToSandbox: (
    symbol: string,
    prices: { trig?: number; stop?: number; target?: number; name?: string }
  ) => void;

  setFlashFilter: (f: FlashFilter) => void;
  setActiveThemeId: (id: string) => void;
  setEchelonMode: (m: "FUNNEL" | "TODAY" | "EVO") => void;
  setSopFields: (patch: { sopRegime?: string; sopTheme?: string; sopPicks?: string[] }) => void;
  setActiveScenario: (s: ScenarioKey) => void;
  applyRiskBook: (rb: RiskBookResponse) => void;
  setTradeLogsLocal: (logs: TradeMirrorEntry[]) => void;

  setAuth: (user: AuthUser | null, token: string | null) => void;
  logoutLocal: () => void;
  setSettingsModalOpen: (open: boolean) => void;
  closeAllModals: () => void;

  pushToast: (toast: Omit<ToastNotice, "id">) => void;
  dismissToast: (id: string) => void;
}

export const useTerminalStore = create<TerminalStore>()(
  persist(
    (set, get) => ({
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
      leftPaneWidth: 272,
      rightPaneWidth: 362,
      reviewRightWidth: 480,
      focusMode: false,

      commandPaletteOpen: false,
      shortcutsHelpOpen: false,
      stockContextMenu: null,
      showKlineMarkers: true,
      showRiskSandbox: false,
      sandboxCapitalWan: 50,
      sandboxRiskPct: 2.0,
      drillModalOpen: false,
      drillMode: "random",
      drillSymbol: null,
      seatDossierTrader: null,
      miniDockOverride: "auto",

      streamMode: "LIVE",
      wsConnected: false,
      sessionLabel: "模拟盯盘",
      liveTicks: {},
      tickFlash: {},
      liveFlashes: [],
      sentinelPushes: [],
      ruleAlerts: [],

      leftTab: "watchlist",
      rightTab: "copilot",
      activeSymbol: "600410.SH",
      klinePeriod: "day",
      klineRange: "1y",
      subIndicator: "vol",
      showMA: true,
      showChip: false,
      showBoll: false,
      pickMode: null,
      customTrigPrice: 13.93,
      customStopPrice: 11.98,
      customTargetPrice: 18.1,

      watchlistGroups: ["全部"],
      watchlistItems: [],
      researchPool: [],
      monitorRules: [],

      agentMessages: [
        {
          id: "welcome-agent",
          agent: "个股诊股助手",
          role: "assistant",
          content:
            "你好！点击左侧任意自选股或按 ⌘K 呼出游资键盘精灵，我会自动读取它的日/周/月 K 线、均线、MACD、筹码分布与板块强弱，随时为你诊断买卖点或生成盘后复盘计划。",
          ts: "就绪",
        },
      ],

      flashFilter: "ALL",
      activeThemeId: "CHIP",
      echelonMode: "FUNNEL",
      sopRegime: "主升强分歧·去弱留强（控仓<=50%，严禁追午后后排）",
      sopTheme: "芯片半导体 + 华为智算 + 光模块算力",
      sopPicks: ["600410.SH", "300502.SZ", "688256.SH"],
      activeScenario: "base",
      slots: EMPTY_SLOTS,
      tradeLogs: [],

      authUser: null,
      accessToken: null,
      settingsModalOpen: false,
      toasts: [],

      setActiveView: (v) =>
        set((st) => ({
          activeView: v,
          previousView: v === "watch" || v === "theme" ? st.previousView : null,
          quickViewSymbol: null,
          stockContextMenu: null,
          pickMode: null,
        })),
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
        const alreadyOpen = Boolean(st.quickViewSymbol);
        if (typeof window !== "undefined" && !alreadyOpen) {
          window.history.pushState({ pgcModal: "quickView", symbol: clean }, "");
        }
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
        const curIdx = st.quickViewIndex >= 0 ? st.quickViewIndex : q.findIndex((x) => x.symbol === st.quickViewSymbol);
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
        if (typeof window !== "undefined" && st.activeView !== "watch") {
          window.history.pushState({ pgcView: "watch", from: st.activeView, symbol: clean }, "");
        }
        set({
          activeSymbol: clean,
          activeView: "watch",
          previousView: origin,
          quickViewSymbol: null,
          stockContextMenu: null,
          pickMode: null,
          chartLayoutMode: opts?.layoutMode ?? st.chartLayoutMode,
          rightTab: opts?.rightTab ?? st.rightTab,
          pendingAgentQuestion: opts?.question ?? st.pendingAgentQuestion,
          recentSymbols: upsertRecent(st.recentSymbols, clean),
        });
      },

      openDualCompare: (otherSymbol) => {
        const clean = otherSymbol.trim().toUpperCase();
        if (!clean) return;
        const st = get();
        const origin = st.activeView !== "watch" ? st.activeView : st.previousView;
        if (typeof window !== "undefined" && st.activeView !== "watch") {
          window.history.pushState({ pgcView: "watch", from: st.activeView, symbol: clean }, "");
        }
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
            // Put into the slot that is NOT activeSymbol (prefer slot 1..3), shifting gracefully
            const replaceIdx = next.findIndex((s) => s !== st.activeSymbol);
            next[replaceIdx >= 0 ? replaceIdx : 3] = clean;
          }
        }

        const origin = jumpToQuad && st.activeView !== "watch" ? st.activeView : st.previousView;
        if (jumpToQuad && typeof window !== "undefined" && st.activeView !== "watch") {
          window.history.pushState({ pgcView: "watch", from: st.activeView, symbol: clean }, "");
        }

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
        if (typeof window !== "undefined" && st.activeView !== "theme") {
          window.history.pushState({ pgcView: "theme", from: st.activeView, theme: q }, "");
        }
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

      toggleOpticTheme: () => {
        const next: OpticTheme = get().opticTheme === "midnight" ? "daylight" : "midnight";
        if (typeof document !== "undefined") {
          document.documentElement.setAttribute("data-optic", next);
        }
        set({ opticTheme: next });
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

      setChartLayoutMode: (mode) => set({ chartLayoutMode: mode, pickMode: null }),
      setQuadSymbols: (symbols) => {
        const clean = symbols
          .map((s) => s.trim().toUpperCase())
          .filter(Boolean)
          .slice(0, 4);
        while (clean.length < 4) {
          const fb = DEFAULT_QUAD_SYMBOLS[clean.length];
          clean.push(clean.includes(fb) ? "000001.SZ" : fb);
        }
        set({ quadSymbols: clean });
      },
      setQuadSlot: (slotIdx, symbol) => {
        const clean = symbol.trim().toUpperCase();
        if (!clean || slotIdx < 0 || slotIdx > 3) return;
        set((st) => {
          const next = [...st.quadSymbols];
          while (next.length < 4) next.push(DEFAULT_QUAD_SYMBOLS[next.length]);
          next[slotIdx] = clean;
          return { quadSymbols: next };
        });
      },
      setCompareSymbol: (symbol) => {
        const clean = symbol.trim().toUpperCase();
        if (clean) set({ compareSymbol: clean });
      },

      toggleLeftPane: () =>
        set((st) => ({ leftPaneCollapsed: !st.leftPaneCollapsed, focusMode: false })),
      toggleRightPane: () =>
        set((st) => ({ rightPaneCollapsed: !st.rightPaneCollapsed, focusMode: false })),
      toggleReviewRight: () => set((st) => ({ reviewRightCollapsed: !st.reviewRightCollapsed })),
      setLeftPaneWidth: (w) =>
        set({ leftPaneWidth: Math.round(Math.max(220, Math.min(390, w))) }),
      setRightPaneWidth: (w) =>
        set({ rightPaneWidth: Math.round(Math.max(296, Math.min(490, w))) }),
      setReviewRightWidth: (w) =>
        set({ reviewRightWidth: Math.round(Math.max(360, Math.min(640, w))) }),
      resetPaneWidths: (target = "all") =>
        set((st) => ({
          leftPaneWidth: target === "all" || target === "left" ? 272 : st.leftPaneWidth,
          rightPaneWidth: target === "all" || target === "right" ? 362 : st.rightPaneWidth,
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

      setCommandPaletteOpen: (open) =>
        set({ commandPaletteOpen: open, stockContextMenu: null }),
      setShortcutsHelpOpen: (open) =>
        set({ shortcutsHelpOpen: open, stockContextMenu: null }),
      openStockContextMenu: (ctx) => set({ stockContextMenu: ctx }),
      closeStockContextMenu: () => set({ stockContextMenu: null }),
      toggleKlineMarkers: () => set((st) => ({ showKlineMarkers: !st.showKlineMarkers })),
      toggleRiskSandbox: () => set((st) => ({ showRiskSandbox: !st.showRiskSandbox })),
      setShowRiskSandbox: (on) => set({ showRiskSandbox: on }),
      setSandboxConfig: (patch) =>
        set((st) => ({
          sandboxCapitalWan:
            patch.capitalWan !== undefined && Number.isFinite(patch.capitalWan) && patch.capitalWan > 0
              ? patch.capitalWan
              : st.sandboxCapitalWan,
          sandboxRiskPct:
            patch.riskPct !== undefined && Number.isFinite(patch.riskPct) && patch.riskPct > 0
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

      setStreamMode: (mode) => set({ streamMode: mode }),
      setWsStatus: (connected, sessionLabel) =>
        set((st) => ({
          wsConnected: connected,
          sessionLabel: sessionLabel ?? st.sessionLabel,
        })),
      applyLiveTicks: (ticks) =>
        set((st) => {
          const next = { ...st.liveTicks };
          const nextFlash = { ...st.tickFlash };
          for (const t of ticks) {
            const sym = t.symbol.toUpperCase();
            const prev = st.liveTicks[sym];
            if (prev && Number.isFinite(t.price) && t.price !== prev.price) {
              const prevSeq = st.tickFlash[sym]?.seq ?? 0;
              nextFlash[sym] = {
                dir: t.price > prev.price ? "up" : "down",
                seq: prevSeq + 1,
              };
            }
            next[sym] = t;
          }
          return { liveTicks: next, tickFlash: nextFlash };
        }),
      pushLiveFlash: (ev) =>
        set((st) => ({
          liveFlashes: [ev, ...st.liveFlashes.filter((x) => x.event_id !== ev.event_id)].slice(0, 30),
        })),
      pushSentinel: (item) =>
        set((st) => ({
          sentinelPushes: [item, ...st.sentinelPushes.filter((x) => x.id !== item.id)].slice(0, 8),
        })),
      pushRuleAlert: (alert) =>
        set((st) => ({
          ruleAlerts: [alert, ...st.ruleAlerts.filter((a) => a.message !== alert.message)].slice(0, 15),
        })),
      clearRuleAlerts: () => set({ ruleAlerts: [] }),

      setLeftTab: (tab) => set({ leftTab: tab }),
      setRightTab: (tab) => set({ rightTab: tab }),
      selectStock: (symbol, jumpToWatch = true, queueCtx) => {
        const clean = symbol.trim().toUpperCase();
        if (!clean) return;
        const st = get();
        // When browsing non-watch pages (盘后复盘/选股入池/题材异动/连板梯队), open an in-place quick-view overlay
        // so the user NEVER loses their review tab, filters, or scroll position, and can flip ←/→ through the list!
        if (jumpToWatch && st.activeView !== "watch") {
          get().openQuickView(clean, queueCtx);
          return;
        }
        const matchedWatch = st.watchlistItems.find((w) => w.symbol === clean);
        set({
          activeSymbol: clean,
          activeView: jumpToWatch ? "watch" : st.activeView,
          recentSymbols: upsertRecent(st.recentSymbols, clean, matchedWatch?.name),
          stockContextMenu: null,
          pickMode: null,
        });
      },
      setKlinePeriod: (p) => set({ klinePeriod: p }),
      setKlineRange: (r) => set({ klineRange: r }),
      setSubIndicator: (s) => set({ subIndicator: s }),
      toggleMA: () => set((st) => ({ showMA: !st.showMA })),
      toggleChip: () => set((st) => ({ showChip: !st.showChip })),
      toggleBoll: () => set((st) => ({ showBoll: !st.showBoll })),
      setPickMode: (m) => set({ pickMode: m }),
      setCustomPrices: ({ trig, stop, target }) =>
        set((st) => ({
          customTrigPrice:
            trig !== undefined && Number.isFinite(trig) ? Number(trig.toFixed(2)) : st.customTrigPrice,
          customStopPrice:
            stop !== undefined && Number.isFinite(stop) ? Number(stop.toFixed(2)) : st.customStopPrice,
          customTargetPrice:
            target !== undefined && Number.isFinite(target)
              ? Number(target.toFixed(2))
              : st.customTargetPrice,
        })),

      setWatchlist: (groups, items) => set({ watchlistGroups: groups, watchlistItems: items }),
      setResearchPool: (pool) => set({ researchPool: pool }),
      setMonitorRules: (rules) => set({ monitorRules: rules }),

      appendAgentMessage: (msg) =>
        set((st) => ({ agentMessages: [...st.agentMessages.slice(-24), msg] })),
      updateAgentMessage: (id, content) =>
        set((st) => ({
          agentMessages: st.agentMessages.map((m) => (m.id === id ? { ...m, content } : m)),
        })),
      clearAgentMessages: () =>
        set({
          agentMessages: [
            {
              id: `welcome-agent-${Date.now()}`,
              agent: "个股诊股助手",
              role: "assistant",
              content:
                "对话已清空重置。点选任意自选股或直接输入问题，我会结合实时走势、均线筹码与板块强弱为你即时诊股。",
              ts: "就绪",
            },
          ],
        }),
      syncPriceRulerToSandbox: (symbol, { trig, stop, target, name }) => {
        const clean = symbol.trim().toUpperCase();
        if (!clean) return;
        const st = get();
        set({
          activeSymbol: clean,
          activeView: "watch",
          previousView: st.activeView !== "watch" ? st.activeView : st.previousView,
          quickViewSymbol: null,
          chartLayoutMode: "single",
          showRiskSandbox: true,
          recentSymbols: upsertRecent(st.recentSymbols, clean, name),
          customTrigPrice:
            trig !== undefined && Number.isFinite(trig) && trig > 0
              ? Number(trig.toFixed(2))
              : st.customTrigPrice,
          customStopPrice:
            stop !== undefined && Number.isFinite(stop) && stop > 0
              ? Number(stop.toFixed(2))
              : st.customStopPrice,
          customTargetPrice:
            target !== undefined && Number.isFinite(target) && target > 0
              ? Number(target.toFixed(2))
              : st.customTargetPrice,
        });
        get().pushToast({
          title: `已同步至中栏风控沙盒：${name || clean}`,
          description: "低吸触发位、纪律止损与波段目标已自动载入仓位试算",
          tone: "success",
        });
      },

      setFlashFilter: (f) => set({ flashFilter: f }),
      setActiveThemeId: (id) => set({ activeThemeId: id }),
      setEchelonMode: (m) => set({ echelonMode: m }),
      setSopFields: (patch) =>
        set((st) => ({
          sopRegime: patch.sopRegime ?? st.sopRegime,
          sopTheme: patch.sopTheme ?? st.sopTheme,
          sopPicks: patch.sopPicks ?? st.sopPicks,
        })),
      setActiveScenario: (s) => set({ activeScenario: s }),
      applyRiskBook: (rb) =>
        set({
          sopRegime: rb.sop_regime,
          sopTheme: rb.sop_theme,
          sopPicks: rb.sop_picks,
          slots: rb.slots,
          tradeLogs: rb.trade_logs,
        }),
      setTradeLogsLocal: (logs) => set({ tradeLogs: logs }),

      setAuth: (user, token) => set({ authUser: user, accessToken: token }),
      logoutLocal: () =>
        set({
          authUser: null,
          accessToken: null,
          slots: EMPTY_SLOTS,
          tradeLogs: [],
          ruleAlerts: [],
        }),
      setSettingsModalOpen: (open) => set({ settingsModalOpen: open }),
      closeAllModals: () =>
        set({
          stockContextMenu: null,
          commandPaletteOpen: false,
          shortcutsHelpOpen: false,
          settingsModalOpen: false,
          drillModalOpen: false,
          seatDossierTrader: null,
          quickViewSymbol: null,
          pickMode: null,
        }),

      pushToast: (toast) => {
        const id = `t-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
        set((st) => ({ toasts: [...st.toasts.slice(-3), { ...toast, id }] }));
      },
      dismissToast: (id) => set((st) => ({ toasts: st.toasts.filter((t) => t.id !== id) })),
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
        authUser: s.authUser,
        accessToken: s.accessToken,
        activeSymbol: s.activeSymbol,
      }),
    }
  )
);

import { useAuthStore } from "../useAuthStore";
import { closedPreview } from "@/stores/stockPreview";
import { ReadingPosition } from "../readingPosition";
import { focusChart } from "../compareSymbols";
import {
  atWatch,
  changeScene,
  chartForStock,
  initialList,
  type ListControls,
  type WatchScenes,
  type WatchSnapshot,
  type WatchTarget,
} from "../watchScenes";
import { mergeBook, type BookBase } from "../bookState";
import type { StateCreator } from "zustand";
import type {
  AgentChatMessage,
  FlashFilter,
  KlineAdjustMode,
  KlinePeriod,
  KlineRange,
  LeftPaneTab,
  MonitorRule,
  PositionSlot,
  ResearchPoolItem,
  RightPaneTab,
  RiskBookResponse,
  ScenarioKey,
  SubIndicator,
  TradeMirrorEntry,
  WatchlistItem,
} from "@/types/terminal";
import type { MainlineFocus } from "../mainline";
import type { TerminalStore } from "../useTerminalStore";
import type { QuickViewQueueContext } from "./navigationSlice";
import { EMPTY_SLOTS, upsertRecent } from "./helpers";

export interface WorkstationSlice {
  preferredChatModel: string;
  preferredChatModelOwner: string;
  setPreferredChatModel: (id: string, owner?: string) => void;
  sheetId: number;
  places: ReadingPosition;
  listControls: ListControls;
  setListControls: (patch: Partial<ListControls>) => void;
  overviewDay: string | null;
  parkedWatch: WatchSnapshot | null;
  watchScenes: WatchScenes;
  selectWatchScene: (target: WatchTarget, fallback?: LeftPaneTab) => void;
  mainlineLevel: "CONCEPT" | "INDUSTRY";
  mainline: MainlineFocus | null;
  focusMainline: (f: MainlineFocus, show?: "chart" | "assistant" | "list") => void;
  leftTab: LeftPaneTab;
  rightTab: RightPaneTab;
  activeSymbol: string;
  klinePeriod: KlinePeriod;
  klineRange: KlineRange;
  klineAdjustMode: KlineAdjustMode;
  subIndicator: SubIndicator;
  showChan: boolean;
  setShowChan: (v: boolean) => void;
  showMA: boolean;
  showChip: boolean;
  showBoll: boolean;
  showTd9: boolean;
  pickMode: "trig" | "stop" | null;
  customTrigPrice: number;
  customStopPrice: number;
  customTargetPrice: number;
  customPricesSymbol: string | null;
  customPricesPinned: boolean;
  customPoolId: string | null;
  chartPlan: string | null;
  chartAlertVersion: string | null;
  setChartPlan: (planId: string | null) => void;

  watchlistGroups: string[];
  watchlistItems: WatchlistItem[];
  researchPool: ResearchPoolItem[];
  monitorRules: MonitorRule[];
  agentMessages: AgentChatMessage[];

  flashFilter: FlashFilter;
  activeThemeId: string;
  echelonMode: "FUNNEL" | "TODAY" | "EVO" | "SAFETY";
  safetySpaceFocusSymbol: string | null;
  bookBase: BookBase | null;
  sopRegime: string;
  sopTheme: string;
  sopPicks: string[];
  activeScenario: ScenarioKey;
  slots: PositionSlot[];
  tradeLogs: TradeMirrorEntry[];

  setLeftTab: (tab: LeftPaneTab) => void;
  setRightTab: (tab: RightPaneTab) => void;
  selectStock: (symbol: string, jumpToWatch?: boolean, queueCtx?: QuickViewQueueContext) => void;
  setKlinePeriod: (p: KlinePeriod) => void;
  setKlineRange: (r: KlineRange) => void;
  setKlineAdjustMode: (a: KlineAdjustMode) => void;
  setSubIndicator: (s: SubIndicator) => void;
  toggleMA: () => void;
  toggleChip: () => void;
  toggleBoll: () => void;
  toggleTd9: () => void;
  setPickMode: (m: "trig" | "stop" | null) => void;
  setCustomPrices: (p: {
    trig?: number;
    stop?: number;
    target?: number;
    symbol?: string;
    pinned?: boolean;
    poolId?: string | null;
  }) => void;

  setWatchlist: (groups: string[], items: WatchlistItem[]) => void;
  setResearchPool: (pool: ResearchPoolItem[]) => void;
  setMonitorRules: (rules: MonitorRule[]) => void;

  appendAgentMessage: (msg: AgentChatMessage) => void;
  updateAgentMessage: (id: string, content: string, engineMode?: string, patch?: Partial<AgentChatMessage>) => void;
  clearAgentMessages: () => void;
  syncPriceRulerToSandbox: (
    symbol: string,
    prices: { trig?: number; stop?: number; target?: number; name?: string; poolId?: string }
  ) => void;

  setFlashFilter: (f: FlashFilter) => void;
  setActiveThemeId: (id: string) => void;
  setEchelonMode: (m: "FUNNEL" | "TODAY" | "EVO" | "SAFETY") => void;
  setSafetySpaceFocusSymbol: (sym: string | null) => void;
  setSopFields: (patch: { sopRegime?: string; sopTheme?: string; sopPicks?: string[] }) => void;
  setActiveScenario: (s: ScenarioKey) => void;
  applyRiskBook: (rb: RiskBookResponse) => void;
  setTradeLogsLocal: (logs: TradeMirrorEntry[]) => void;
  resetUserPortfolio: () => void;
}

export const createWorkstationSlice: StateCreator<TerminalStore, [], [], WorkstationSlice> = (set, get) => ({
  preferredChatModel: "auto",
  preferredChatModelOwner: "",
  setPreferredChatModel: (id, owner = useAuthStore.getState().authUser?.user_id ?? "") =>
    set({ preferredChatModel: id, preferredChatModelOwner: owner }),
  sheetId: 0,
  places: new ReadingPosition(),
  listControls: initialList,
  setListControls: (patch) => set((s) => ({ listControls: { ...s.listControls, ...patch } })),
  overviewDay: null,
  parkedWatch: null,
  watchScenes: {},
  selectWatchScene: (target, fallback) => set((st) => changeScene(st, target, fallback)),
  mainlineLevel: "CONCEPT",
  mainline: null,
  leftTab: "watchlist",
  rightTab: "copilot",
  activeSymbol: "600410.SH",
  klinePeriod: "day",
  klineRange: "1y",
  klineAdjustMode: "qfq",
  subIndicator: "vol",
  showChan: false,
  setShowChan: showChan => set({ showChan }),
  showMA: true,
  showChip: false,
  showBoll: false,
  showTd9: false,
  pickMode: null,
  customTrigPrice: 0,
  customStopPrice: 0,
  customTargetPrice: 0,
  customPricesSymbol: null,
  customPricesPinned: false,
  customPoolId: null,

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
        "你好！点击左侧主线强势/自选股或按 ⌘K 呼出键盘精灵，我会自动读取日/周/月 K 线、均线、MACD、筹码分布与板块强弱，随时为你诊断买卖点或生成盘后复盘计划。",
      ts: "就绪",
    },
  ],

  flashFilter: "ALL",
  activeThemeId: "CHIP",
  echelonMode: "FUNNEL",
  safetySpaceFocusSymbol: null,
  bookBase: null,
  sopRegime: "",
  sopTheme: "",
  sopPicks: [],
  activeScenario: "base",
  slots: EMPTY_SLOTS,
  tradeLogs: [],

  setLeftTab: (tab) =>
    set((st) => {
      if (st.watchPanel === "chart" && tab === "auction") return changeScene(st, "auction");
      const restore =
        st.watchPanel === "chart" && st.leftTab === "auction" ? changeScene(st, "single", tab) : {};
      return {
        ...restore,
        leftTab: tab,
        ...(tab === "mainline" ? {} : { mainline: null }),
        mobileWatchPane: st.mobileWatchPane,
        leftPaneCollapsed: false,
        focusMode: false,
      };
    }),
  focusMainline: (focus, show = "chart") => {
    if (!/^\d{6}\.(SH|SZ|BJ)$/.test(focus.symbol) || !focus.code || !focus.day) return;
    set((st) => ({
      mainline: focus,
      activeSymbol: focus.symbol,
      chartPlan: null,
      chartAlertVersion: null,
      recentSymbols: upsertRecent(st.recentSymbols, focus.symbol, focus.stock),
      leftTab: "mainline",
      watchPanel: "chart",
      mobileWatchPane: show,
      pickMode: null,
      stockContextMenu: null,
      ...(show === "assistant" ? { rightTab: "copilot" as const, rightPaneCollapsed: false } : {}),
      ...focusChart(st, focus.symbol),
    }));
  },
  setRightTab: (tab) => set({ rightTab: tab, mobileWatchPane: "assistant" }),
  selectStock: (symbol, jumpToWatch = true, queueCtx) => {
    const clean = symbol.trim().toUpperCase();
    if (!clean) return;
    const st = get();
    if (jumpToWatch && st.activeView !== "watch") {
      get().openQuickView(clean, queueCtx);
      return;
    }
    const matchedWatch = st.watchlistItems.find((w) => w.symbol === clean);
    set({
      activeSymbol: clean,
      chartPlan: clean === st.activeSymbol ? st.chartPlan : null,
      chartAlertVersion: clean === st.activeSymbol ? st.chartAlertVersion : null,
      ...focusChart(st, clean),
      mainline: null,
      watchPanel: "chart",
      mobileWatchPane: "chart",
      activeView: jumpToWatch ? "watch" : st.activeView,
      recentSymbols: upsertRecent(st.recentSymbols, clean, matchedWatch?.name),
      stockContextMenu: null,
      pickMode: null,
    });
  },
  setKlinePeriod: (p) => set({ klinePeriod: p, pickMode: null }),
  setKlineRange: (r) => set({ klineRange: r }),
  setKlineAdjustMode: (a) => set({ klineAdjustMode: a }),
  setSubIndicator: (s) => set({ subIndicator: s }),
  toggleMA: () => set((st) => ({ showMA: !st.showMA })),
  toggleChip: () => set((st) => ({ showChip: !st.showChip })),
  toggleBoll: () => set((st) => ({ showBoll: !st.showBoll })),
  toggleTd9: () => set((st) => ({ showTd9: !st.showTd9 })),
  chartPlan: null,
  chartAlertVersion: null,
  setChartPlan: (chartPlan) => set({ chartPlan, chartAlertVersion: null }),
  setPickMode: (m) => set({ pickMode: m }),
  setCustomPrices: ({ trig, stop, target, symbol, pinned, poolId }) =>
    set((st) => {
      const key = symbol?.trim().toUpperCase() ?? st.customPricesSymbol;
      const same = st.customPricesSymbol === key;
      const level = (next: number | undefined, before: number) =>
        next === undefined
          ? same
            ? before
            : 0
          : Number.isFinite(next) && next > 0
            ? Number(next.toFixed(2))
            : 0;
      return {
        customTrigPrice: level(trig, st.customTrigPrice),
        customStopPrice: level(stop, st.customStopPrice),
        customTargetPrice: level(target, st.customTargetPrice),
        customPricesSymbol: key,
        customPricesPinned: pinned ?? true,
        customPoolId: poolId ?? null,
      };
    }),

  setWatchlist: (groups, items) => set({ watchlistGroups: groups, watchlistItems: items }),
  setResearchPool: (pool) => set({ researchPool: pool }),
  setMonitorRules: (rules) =>
    set((st) => {
      const symbols = new Set(
        rules.filter((r) => r.enabled && !r.over_limit_paused && !r.plan_stale).map((r) => r.symbol)
      );
      const changed = st.researchPool.some((row) => !!row.alerts_mounted !== symbols.has(row.symbol));
      return {
        monitorRules: rules,
        researchPool: changed
          ? st.researchPool.map((row) => ({ ...row, alerts_mounted: symbols.has(row.symbol) }))
          : st.researchPool,
      };
    }),

  appendAgentMessage: (msg) => set((st) => ({ agentMessages: [...st.agentMessages.slice(-24), msg] })),
  updateAgentMessage: (id, content, engineMode, patch) =>
    set((st) => ({
      agentMessages: st.agentMessages.map((m) =>
        m.id === id ? { ...m, ...patch, content, ...(engineMode ? { engineMode } : {}) } : m
      ),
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
  syncPriceRulerToSandbox: (symbol, { trig, stop, target, name, poolId }) => {
    const clean = symbol.trim().toUpperCase();
    if (!clean) return;
    const st = get();
    const base = atWatch(st);
    if (
      !(
        trig &&
        stop &&
        target &&
        [trig, stop, target].every(Number.isFinite) &&
        target > trig &&
        trig > stop &&
        stop > 0
      )
    ) {
      st.pushToast({ title: "价格不完整，请核对观察价、防守和目标", tone: "warn" });
      return;
    }
    set({
      ...(st.parkedWatch ?? {}),
      ...chartForStock(base, clean, "single"),
      parkedWatch: null,
      chartPlan: null,
      chartAlertVersion: null,
      klinePeriod: "day",
      klineAdjustMode: "none",
      customPoolId: poolId ?? null,
      activeView: "watch",
      previousView: st.activeView !== "watch" ? st.activeView : st.previousView,
      ...closedPreview,
      chartLayoutMode: "single",
      showRiskSandbox: true,
      mobileWatchPane: "chart",
      recentSymbols: upsertRecent(st.recentSymbols, clean, name),
      customTrigPrice: Number(trig.toFixed(2)),
      customStopPrice: Number(stop.toFixed(2)),
      customTargetPrice: Number(target.toFixed(2)),
      customPricesSymbol: clean,
      customPricesPinned: true,
    });
    get().pushToast({
      title: (name || clean) + " · 已带入盈亏沙盘，尚未保存",
      tone: "success",
    });
  },

  setFlashFilter: (f) => set({ flashFilter: f }),
  setActiveThemeId: (id) => set({ activeThemeId: id }),
  setEchelonMode: (m) => set({ echelonMode: m }),
  setSafetySpaceFocusSymbol: (sym) => set({ safetySpaceFocusSymbol: sym ? sym.trim().toUpperCase() : null }),
  setSopFields: (patch) =>
    set((st) => ({
      sopRegime: patch.sopRegime ?? st.sopRegime,
      sopTheme: patch.sopTheme ?? st.sopTheme,
      sopPicks: patch.sopPicks ?? st.sopPicks,
    })),
  setActiveScenario: (s) => set({ activeScenario: s }),
  applyRiskBook: (rb) => set((st) => mergeBook(st, rb)),
  setTradeLogsLocal: (logs) => set({ tradeLogs: logs }),
  resetUserPortfolio: () =>
    set({
      onboardingStage: "idle",
      onboardingStep: 0,
      sheetId: 0,
      places: new ReadingPosition(),
      listControls: initialList,
      overviewDay: null,
      parkedWatch: null,
      watchScenes: {},
      showRiskSandbox: false,
      mainline: null,
      mainlineLevel: "CONCEPT",
      lockedCopilotSymbol: null,
      pendingAgentQuestion: null,
      questionSymbol: null,
      questionContextDay: null,
      watchlistGroups: ["全部"],
      watchlistItems: [],
      bookBase: null,
      sopRegime: "",
      sopTheme: "",
      sopPicks: [],
      slots: EMPTY_SLOTS,
      tradeLogs: [],
      researchPool: [],
      monitorRules: [],
      customPricesSymbol: null,
      customPricesPinned: false,
      customPoolId: null,
      customTrigPrice: 0,
      customStopPrice: 0,
      customTargetPrice: 0,
      chartPlan: null,
      chartAlertVersion: null,
      pickMode: null,
      agentMessages: [
        {
          id: `welcome-agent-${Date.now()}`,
          agent: "个股诊股助手",
          role: "assistant",
          content:
            "你好！点击左侧主线强势/自选股或按 ⌘K 呼出键盘精灵，我会自动读取日/周/月 K 线、均线、MACD、筹码分布与板块强弱，随时为你诊断买卖点或生成盘后复盘计划。",
          ts: "就绪",
        },
      ],
    }),
});

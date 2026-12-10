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
import type { TerminalStore } from "../useTerminalStore";
import type { QuickViewQueueContext } from "./navigationSlice";
import { EMPTY_SLOTS, upsertRecent } from "./helpers";

export interface WorkstationSlice {
  leftTab: LeftPaneTab;
  rightTab: RightPaneTab;
  activeSymbol: string;
  klinePeriod: KlinePeriod;
  klineRange: KlineRange;
  klineAdjustMode: KlineAdjustMode;
  subIndicator: SubIndicator;
  showMA: boolean;
  showChip: boolean;
  showBoll: boolean;
  pickMode: "trig" | "stop" | null;
  customTrigPrice: number;
  customStopPrice: number;
  customTargetPrice: number;
  customPricesSymbol: string | null;
  customPricesPinned: boolean;

  watchlistGroups: string[];
  watchlistItems: WatchlistItem[];
  researchPool: ResearchPoolItem[];
  monitorRules: MonitorRule[];
  agentMessages: AgentChatMessage[];

  flashFilter: FlashFilter;
  activeThemeId: string;
  echelonMode: "FUNNEL" | "TODAY" | "EVO" | "SAFETY";
  safetySpaceFocusSymbol: string | null;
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
  setPickMode: (m: "trig" | "stop" | null) => void;
  setCustomPrices: (p: {
    trig?: number;
    stop?: number;
    target?: number;
    symbol?: string;
    pinned?: boolean;
  }) => void;

  setWatchlist: (groups: string[], items: WatchlistItem[]) => void;
  setResearchPool: (pool: ResearchPoolItem[]) => void;
  setMonitorRules: (rules: MonitorRule[]) => void;

  appendAgentMessage: (msg: AgentChatMessage) => void;
  updateAgentMessage: (id: string, content: string, engineMode?: string) => void;
  clearAgentMessages: () => void;
  syncPriceRulerToSandbox: (
    symbol: string,
    prices: { trig?: number; stop?: number; target?: number; name?: string }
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

export const createWorkstationSlice: StateCreator<TerminalStore, [], [], WorkstationSlice> = (
  set,
  get
) => ({
  leftTab: "watchlist",
  rightTab: "copilot",
  activeSymbol: "600410.SH",
  klinePeriod: "day",
  klineRange: "1y",
  klineAdjustMode: "qfq",
  subIndicator: "vol",
  showMA: true,
  showChip: false,
  showBoll: false,
  pickMode: null,
  customTrigPrice: 13.93,
  customStopPrice: 11.98,
  customTargetPrice: 18.1,
  customPricesSymbol: null,
  customPricesPinned: false,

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
  sopRegime: "",
  sopTheme: "",
  sopPicks: [],
  activeScenario: "base",
  slots: EMPTY_SLOTS,
  tradeLogs: [],

  setLeftTab: (tab) => set({ leftTab: tab }),
  setRightTab: (tab) => set({ rightTab: tab }),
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
      activeView: jumpToWatch ? "watch" : st.activeView,
      recentSymbols: upsertRecent(st.recentSymbols, clean, matchedWatch?.name),
      stockContextMenu: null,
      pickMode: null,
    });
  },
  setKlinePeriod: (p) => set({ klinePeriod: p === "intraday" ? "day" : p }),
  setKlineRange: (r) => set({ klineRange: r }),
  setKlineAdjustMode: (a) => set({ klineAdjustMode: a }),
  setSubIndicator: (s) => set({ subIndicator: s }),
  toggleMA: () => set((st) => ({ showMA: !st.showMA })),
  toggleChip: () => set((st) => ({ showChip: !st.showChip })),
  toggleBoll: () => set((st) => ({ showBoll: !st.showBoll })),
  setPickMode: (m) => set({ pickMode: m }),
  setCustomPrices: ({ trig, stop, target, symbol, pinned }) =>
    set((st) => ({
      customTrigPrice:
        trig !== undefined && Number.isFinite(trig) ? Number(trig.toFixed(2)) : st.customTrigPrice,
      customStopPrice:
        stop !== undefined && Number.isFinite(stop) ? Number(stop.toFixed(2)) : st.customStopPrice,
      customTargetPrice:
        target !== undefined && Number.isFinite(target)
          ? Number(target.toFixed(2))
          : st.customTargetPrice,
      customPricesSymbol: symbol !== undefined ? symbol.trim().toUpperCase() : st.customPricesSymbol,
      customPricesPinned: pinned !== undefined ? pinned : st.customPricesPinned,
    })),

  setWatchlist: (groups, items) => set({ watchlistGroups: groups, watchlistItems: items }),
  setResearchPool: (pool) => set({ researchPool: pool }),
  setMonitorRules: (rules) => set({ monitorRules: rules }),

  appendAgentMessage: (msg) =>
    set((st) => ({ agentMessages: [...st.agentMessages.slice(-24), msg] })),
  updateAgentMessage: (id, content, engineMode) =>
    set((st) => ({
      agentMessages: st.agentMessages.map((m) =>
        m.id === id ? { ...m, content, ...(engineMode ? { engineMode } : {}) } : m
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
      customPricesSymbol: clean,
      customPricesPinned: true,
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
  setSafetySpaceFocusSymbol: (sym) =>
    set({ safetySpaceFocusSymbol: sym ? sym.trim().toUpperCase() : null }),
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
  resetUserPortfolio: () =>
    set({
      watchlistGroups: ["全部"],
      watchlistItems: [],
      sopRegime: "",
      sopTheme: "",
      sopPicks: [],
      slots: EMPTY_SLOTS,
      tradeLogs: [],
      researchPool: [],
      monitorRules: [],
      customPricesSymbol: null,
      customPricesPinned: false,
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

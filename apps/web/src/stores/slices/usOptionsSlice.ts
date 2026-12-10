import type { StateCreator } from "zustand";
import type {
  ApiUsLabLegInput,
  ApiUsMonitorRuleItem,
  ApiUsOptionContractItem,
  ApiUsUniverseSymbolItem,
} from "@pgc-ai/api-contract";
import type { TerminalStore } from "../useTerminalStore";

export type UsKlinePeriod = "day" | "intraday" | "week";
export type UsCycleFilter = "ALL" | "0DTE" | "WEEKLY" | "MONTHLY";
export type UsRightTab = "copilot" | "rules" | "flow";

export interface UsLabDraftState {
  draftId: string;
  underlying: string;
  strategyName: string;
  strategyType: string;
  legs: ApiUsLabLegInput[];
}

export interface UsOptionsSlice {
  usSelectedSymbol: string;
  usSelectedExpiration: string | null;
  usKlinePeriod: UsKlinePeriod;
  usCycleFilter: UsCycleFilter;
  usRightTab: UsRightTab;
  usShowGexOverlay: boolean;
  usUniverse: ApiUsUniverseSymbolItem[];
  usRules: ApiUsMonitorRuleItem[];
  usSelectedContract: ApiUsOptionContractItem | null;
  usPrefillRuleSymbol: string | null;
  usLabDraft: UsLabDraftState | null;

  setUsSelectedSymbol: (symbol: string) => void;
  setUsSelectedExpiration: (exp: string | null) => void;
  setUsKlinePeriod: (period: UsKlinePeriod) => void;
  setUsCycleFilter: (filter: UsCycleFilter) => void;
  setUsRightTab: (tab: UsRightTab) => void;
  toggleUsGexOverlay: () => void;
  setUsUniverse: (items: ApiUsUniverseSymbolItem[]) => void;
  setUsRules: (rules: ApiUsMonitorRuleItem[]) => void;
  setUsSelectedContract: (contract: ApiUsOptionContractItem | null) => void;
  prefillUsRuleSymbol: (symbol: string) => void;
  clearUsPrefillRuleSymbol: () => void;
  loadUsLabDraft: (draft: {
    draftId?: string;
    underlying: string;
    strategyName: string;
    strategyType: string;
    legs: ApiUsLabLegInput[];
  }) => void;
  clearUsLabDraft: () => void;
  resetUsUserPortfolio: () => void;
}

export const createUsOptionsSlice: StateCreator<TerminalStore, [], [], UsOptionsSlice> = (set) => ({
  usSelectedSymbol: "NVDA",
  usSelectedExpiration: null,
  usKlinePeriod: "day",
  usCycleFilter: "ALL",
  usRightTab: "copilot",
  usShowGexOverlay: true,
  usUniverse: [],
  usRules: [],
  usSelectedContract: null,
  usPrefillRuleSymbol: null,
  usLabDraft: null,

  setUsSelectedSymbol: (symbol) => {
    const clean = symbol.trim().toUpperCase();
    if (!clean) return;
    set((st) =>
      st.usSelectedSymbol === clean
        ? st
        : {
            usSelectedSymbol: clean,
            usSelectedExpiration: null,
            usSelectedContract: null,
          }
    );
  },
  setUsSelectedExpiration: (exp) => set({ usSelectedExpiration: exp }),
  setUsKlinePeriod: (period) => set({ usKlinePeriod: period }),
  setUsCycleFilter: (filter) => set({ usCycleFilter: filter }),
  setUsRightTab: (tab) => set({ usRightTab: tab }),
  toggleUsGexOverlay: () => set((st) => ({ usShowGexOverlay: !st.usShowGexOverlay })),
  setUsUniverse: (items) => set({ usUniverse: items }),
  setUsRules: (rules) => set({ usRules: rules }),
  setUsSelectedContract: (contract) => set({ usSelectedContract: contract }),
  prefillUsRuleSymbol: (symbol) =>
    set({
      usPrefillRuleSymbol: symbol.trim().toUpperCase(),
      usRightTab: "rules",
      rightPaneCollapsed: false,
      focusMode: false,
    }),
  clearUsPrefillRuleSymbol: () => set({ usPrefillRuleSymbol: null }),
  loadUsLabDraft: (draft) =>
    set({
      marketMode: "US",
      activeView: "us_lab",
      usLabDraft: {
        draftId: draft.draftId || `draft-${Date.now().toString(36)}`,
        underlying: draft.underlying.trim().toUpperCase(),
        strategyName: draft.strategyName,
        strategyType: draft.strategyType,
        legs: draft.legs,
      },
    }),
  clearUsLabDraft: () => set({ usLabDraft: null }),
  resetUsUserPortfolio: () => set({ usRules: [] }),
});

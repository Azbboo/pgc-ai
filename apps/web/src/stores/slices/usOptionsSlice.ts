import type { EditableLabLeg } from "@/lib/usLabHelpers";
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
  reference?: EditableLabLeg["reference"];
  underlying: string;
  strategyName: string;
  strategyType: string;
  legs: ApiUsLabLegInput[];
}

import { chainDefaults, chainLayout, type ChainLayout } from "@/lib/usChainLayout";
export interface UsOptionsSlice extends ChainLayout {
  setUsChainLayout: (layout: Partial<ChainLayout>) => void;
  usSelectedSymbol: string;
  usSelectedExpiration: string | null;
  usKlinePeriod: UsKlinePeriod;
  usCycleFilter: UsCycleFilter;
  usRightTab: UsRightTab;
  usShowGexOverlay: boolean;
  usUniverse: ApiUsUniverseSymbolItem[];
  usRules: ApiUsMonitorRuleItem[];
  usSelectedContract: ApiUsOptionContractItem | null;
  usPendingContract: string | null;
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
  loadUsLabDraft: (draft: Omit<UsLabDraftState, "draftId"> & { draftId?: string }) => void;
  clearUsLabDraft: () => void;
  resetUsUserPortfolio: () => void;
}

export const createUsOptionsSlice: StateCreator<TerminalStore, [], [], UsOptionsSlice> = (set) => ({
  ...chainDefaults,
  setUsChainLayout: (patch) => set((st) => chainLayout({ ...st, ...patch })),
  usSelectedSymbol: "NVDA",
  usSelectedExpiration: null,
  usKlinePeriod: "day",
  usCycleFilter: "ALL",
  usRightTab: "copilot",
  usShowGexOverlay: true,
  usUniverse: [],
  usRules: [],
  usSelectedContract: null,
  usPendingContract: null,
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
            usPendingContract: null,
            usLabDraft: null,
            usPrefillRuleSymbol: null,
          }
    );
  },
  setUsSelectedExpiration: (exp) =>
    set((st) =>
      exp === st.usSelectedExpiration
        ? st
        : {
            usSelectedExpiration: exp,
            usSelectedContract: null,
            usPendingContract: null,
            usPrefillRuleSymbol: null,
          }
    ),
  setUsKlinePeriod: (period) => set({ usKlinePeriod: period }),
  setUsCycleFilter: (filter) => set({ usCycleFilter: filter }),
  setUsRightTab: (tab) => set({ usRightTab: tab }),
  toggleUsGexOverlay: () => set((st) => ({ usShowGexOverlay: !st.usShowGexOverlay })),
  setUsUniverse: (items) => set({ usUniverse: items }),
  setUsRules: (rules) => set({ usRules: rules }),
  setUsSelectedContract: (contract) => set({ usSelectedContract: contract, usPendingContract: null }),
  prefillUsRuleSymbol: (symbol) =>
    set({
      usPrefillRuleSymbol: symbol.trim().toUpperCase(),
      usRightTab: "rules",
      rightPaneCollapsed: false,
      focusMode: false,
    }),
  clearUsPrefillRuleSymbol: () => set({ usPrefillRuleSymbol: null }),
  loadUsLabDraft: (draft) => {
    const underlying = draft.underlying.trim().toUpperCase();
    if (
      !underlying ||
      !draft.legs.length ||
      draft.legs.some((leg) => leg.underlying && leg.underlying !== underlying)
    )
      return;
    set((st) => ({
      ...(underlying !== st.usSelectedSymbol
        ? {
            usSelectedSymbol: underlying,
            usSelectedExpiration: null,
            usSelectedContract: null,
            usPendingContract: null,
            usPrefillRuleSymbol: null,
          }
        : {}),
      marketMode: "US",
      activeView: "us_lab",
      usLabDraft: {
        draftId: draft.draftId || `draft-${Date.now().toString(36)}`,
        underlying: draft.underlying.trim().toUpperCase(),
        strategyName: draft.strategyName,
        strategyType: draft.strategyType,
        legs: draft.legs,
        reference: draft.reference,
      },
    }));
  },
  clearUsLabDraft: () => set({ usLabDraft: null }),
  resetUsUserPortfolio: () =>
    set({
      usRules: [],
      usLabDraft: null,
      usSelectedContract: null,
      usPendingContract: null,
      usSelectedExpiration: null,
      usPrefillRuleSymbol: null,
    }),
});

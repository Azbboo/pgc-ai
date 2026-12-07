import { beforeEach, describe, expect, it, vi } from "vitest";

const memoryStorage = new Map<string, string>();
if (typeof globalThis.localStorage === "undefined") {
  Object.defineProperty(globalThis, "localStorage", {
    value: {
      getItem: (k: string) => memoryStorage.get(k) ?? null,
      setItem: (k: string, v: string) => {
        memoryStorage.set(k, v);
      },
      removeItem: (k: string) => {
        memoryStorage.delete(k);
      },
      clear: () => {
        memoryStorage.clear();
      },
    },
    configurable: true,
  });
}

import {
  performLocalLogout,
  useAuthStore,
  useRealtimeTickStore,
  useTerminalStore,
} from "../useTerminalStore";

describe("US Options Store Slice & Realtime Isolation", () => {
  beforeEach(() => {
    performLocalLogout();
    useTerminalStore.setState({
      marketMode: "CN_A",
      colorScheme: "red-up",
      activeView: "watch",
      activeSymbol: "600410.SH",
      usSelectedSymbol: "NVDA",
      usSelectedExpiration: null,
      usLabDraft: null,
      usRules: [],
    });
    useRealtimeTickStore.setState({
      usWsConnected: false,
      usTicks: {},
      usTickFlash: {},
      usFlowEvents: [],
      usRuleAlerts: [],
    });
  });

  it("toggles marketMode and colorScheme without disturbing CN_A activeSymbol", () => {
    const st = useTerminalStore.getState();
    st.setMarketMode("US");
    st.setColorScheme("green-up");
    st.setUsSelectedSymbol("SPY");
    st.setUsSelectedExpiration("2026-12-18");

    const next = useTerminalStore.getState();
    expect(next.marketMode).toBe("US");
    expect(next.colorScheme).toBe("green-up");
    expect(next.usSelectedSymbol).toBe("SPY");
    expect(next.usSelectedExpiration).toBe("2026-12-18");
    expect(next.activeSymbol).toBe("600410.SH");

    next.setUsSelectedSymbol("QQQ");
    expect(useTerminalStore.getState().usSelectedExpiration).toBeNull();
  });

  it("loads strategy draft into usLabDraft and switches activeView to us_lab", () => {
    useTerminalStore.getState().loadUsLabDraft({
      draftId: "draft-1",
      underlying: "nvda",
      strategyName: "牛市看涨价差",
      strategyType: "BULL_CALL_SPREAD",
      legs: [
        {
          occ_symbol: "O:NVDA261218C00140000",
          option_type: "call",
          side: "BUY",
          strike: 140,
          expiration: "2026-12-18",
          contracts: 2,
          entry_price: 8.5,
        },
      ],
    });

    const s = useTerminalStore.getState();
    expect(s.marketMode).toBe("US");
    expect(s.activeView).toBe("us_lab");
    expect(s.usLabDraft?.underlying).toBe("NVDA");
    expect(s.usLabDraft?.legs).toHaveLength(1);

    s.clearUsLabDraft();
    expect(useTerminalStore.getState().usLabDraft).toBeNull();

    // Selecting a new symbol after clearing draft must not restore the stale draft
    s.setUsSelectedSymbol("AAPL");
    expect(useTerminalStore.getState().usSelectedSymbol).toBe("AAPL");
    expect(useTerminalStore.getState().usLabDraft).toBeNull();
  });

  it("isolates US WS ticks in useRealtimeTickStore and clears usRuleAlerts + usRules on logout", () => {
    const terminalListener = vi.fn();
    const unsub = useTerminalStore.subscribe(terminalListener);

    useRealtimeTickStore.getState().applyUsTick({
      symbol: "NVDA",
      price: 140.0,
      pct_chg: 1.5,
    });
    useRealtimeTickStore.getState().applyUsTick({
      symbol: "NVDA",
      price: 141.2,
      pct_chg: 2.3,
    });

    expect(terminalListener).not.toHaveBeenCalled();
    expect(useRealtimeTickStore.getState().usTickFlash["NVDA"]).toEqual({
      dir: "up",
      seq: 1,
    });
    unsub();

    useAuthStore.getState().setAuth(
      { user_id: "u-1", username: "us_trader", display_name: "美股交易员", role: "trader" },
      "tok"
    );
    useTerminalStore.getState().setUsRules([
      {
        rule_id: "ur-1",
        symbol: "NVDA",
        name: "NVDA Call墙",
        rule_label: "触及GEX墙",
        rule_type: "GEX_WALL_TOUCH",
        threshold: 150,
        user_id: "u-1",
      },
    ]);
    useRealtimeTickStore.getState().pushUsRuleAlert({
      id: "ua-1",
      rule_id: "ur-1",
      symbol: "NVDA",
      name: "NVDA Call墙",
      rule_type: "GEX_WALL_TOUCH",
      threshold: 150,
      message: "触发告警",
      triggered_at: "10:00:00",
    });

    performLocalLogout();
    expect(useTerminalStore.getState().usRules).toEqual([]);
    expect(useRealtimeTickStore.getState().usRuleAlerts).toEqual([]);
  });
});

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
  hasSessionHint,
  performLocalLogout,
  PGC_SESSION_HINT_KEY,
  useAuthStore,
  useRealtimeTickStore,
  useTerminalStore,
} from "../useTerminalStore";

describe("Split Zustand stores isolation & lifecycle", () => {
  beforeEach(() => {
    performLocalLogout();
    useRealtimeTickStore.setState({
      liveTicks: {},
      tickFlash: {},
      liveFlashes: [],
      sentinelPushes: [],
      ruleAlerts: [],
    });
  });

  it("isolates high-frequency WS tick updates so useTerminalStore subscribers never re-run", () => {
    const terminalListener = vi.fn();
    const authListener = vi.fn();
    const unsubTerminal = useTerminalStore.subscribe(terminalListener);
    const unsubAuth = useAuthStore.subscribe(authListener);

    useRealtimeTickStore.getState().applyLiveTicks([
      { symbol: "600410.SH", price: 15.2, pct_chg: 3.5, vwap: 15.0 },
    ]);
    useRealtimeTickStore.getState().applyLiveTicks([
      { symbol: "600410.SH", price: 15.5, pct_chg: 5.5, vwap: 15.1 },
    ]);

    expect(terminalListener).not.toHaveBeenCalled();
    expect(authListener).not.toHaveBeenCalled();
    expect(useRealtimeTickStore.getState().liveTicks["600410.SH"]?.price).toBe(15.5);
    expect(useRealtimeTickStore.getState().tickFlash["600410.SH"]).toEqual({
      dir: "up",
      seq: 1,
    });

    unsubTerminal();
    unsubAuth();
  });

  it("atomically clears auth, user portfolio, and rule alerts on performLocalLogout", () => {
    useAuthStore.getState().setAuth(
      { user_id: "u-1", username: "trader1", display_name: "游资甲", role: "trader" },
      "tok-secret"
    );
    useTerminalStore.getState().setMonitorRules([
      {
        rule_id: "r1",
        symbol: "600410.SH",
        name: "华胜天成",
        rule_type: "STOP_LOSS",
        rule_label: "止损",
        threshold: 12.0,
        note: "",
        enabled: true,
        live_price: 13.0,
        live_pct: 1.2,
        dist_pct: 7.7,
        last_triggered_at: null,
      },
    ]);
    useRealtimeTickStore.getState().pushRuleAlert({
      id: "a1",
      rule_id: "r1",
      symbol: "600410.SH",
      name: "华胜天成",
      severity: "danger",
      live_price: 11.9,
      live_pct: -4.2,
      message: "触发止损",
      ts: "10:30:00",
    });

    performLocalLogout();

    expect(useAuthStore.getState().authUser).toBeNull();
    expect(useAuthStore.getState().accessToken).toBeNull();
    expect(useTerminalStore.getState().monitorRules).toEqual([]);
    expect(useTerminalStore.getState().researchPool).toEqual([]);
    expect(useRealtimeTickStore.getState().ruleAlerts).toEqual([]);
  });

  it("steps through quick-view stock queues and syncs route views cleanly", () => {
    const store = useTerminalStore.getState();
    store.syncViewFromRoute("screener");
    expect(useTerminalStore.getState().activeView).toBe("screener");

    store.openQuickView("600410.SH", {
      title: "选股队列",
      items: [
        { symbol: "600410.SH", name: "华胜天成" },
        { symbol: "300502.SZ", name: "新易盛" },
      ],
    });
    expect(useTerminalStore.getState().quickViewSymbol).toBe("600410.SH");

    useTerminalStore.getState().stepQuickView(1);
    expect(useTerminalStore.getState().quickViewSymbol).toBe("300502.SZ");
    expect(useTerminalStore.getState().activeSymbol).toBe("300502.SZ");

    useTerminalStore.getState().closeQuickView();
    expect(useTerminalStore.getState().quickViewSymbol).toBeNull();
  });

  it("tracks non-sensitive pgc_session_hint flag without persisting tokens or PII", () => {
    expect(hasSessionHint()).toBe(false);
    expect(localStorage.getItem(PGC_SESSION_HINT_KEY)).toBeNull();

    useAuthStore.getState().setAuth(
      { user_id: "u-2", username: "trader2", display_name: "测试员", role: "trader" },
      "tok-ephemeral"
    );
    expect(hasSessionHint()).toBe(true);
    expect(localStorage.getItem(PGC_SESSION_HINT_KEY)).toBe("1");

    performLocalLogout();
    expect(hasSessionHint()).toBe(false);
    expect(localStorage.getItem(PGC_SESSION_HINT_KEY)).toBeNull();
  });
});

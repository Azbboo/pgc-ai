import { afterEach, describe, expect, it } from "vitest";
import { layoutPreferences } from "../layoutPreferences";
import { performLocalLogout, useRealtimeTickStore, useTerminalStore } from "../useTerminalStore";

afterEach(performLocalLogout);

describe("private workspace", () => {
  it("stores presentation preferences without saving instruments, questions or capital to a layout", () => {
    useTerminalStore.setState({
      activeSymbol: "000001.SZ",
      sandboxCapitalWan: 936,
      pendingAgentQuestion: "个人记录",
      klinePeriod: "week",
    });
    const layout = layoutPreferences(useTerminalStore.getState());
    expect(layout.klinePeriod).toBe("week");
    for (const key of ["activeSymbol", "sandboxCapitalWan", "pendingAgentQuestion", "recentSymbols"]) {
      expect(layout).not.toHaveProperty(key);
    }
    performLocalLogout();
    const cleared = useTerminalStore.getState();
    expect(cleared.pendingAgentQuestion).toBeNull();
    expect(cleared.sandboxCapitalWan).toBe(useTerminalStore.getInitialState().sandboxCapitalWan);
    expect(cleared.activeSymbol).toBe(useTerminalStore.getInitialState().activeSymbol);
  });

  it("rejects stale and invalid updates within one batch and protects live prices from snapshots", () => {
    const tick = { symbol: "000001.SZ", price: 12, pct_chg: 1, vwap: 11.9, trade_date: "2026-12-04" };
    const { applyLiveTicks } = useRealtimeTickStore.getState();
    applyLiveTicks([tick, { ...tick, price: 10, trade_date: "2026-12-03" }]);
    applyLiveTicks([
      { ...tick, price: 9, trade_date: undefined },
      { ...tick, price: 0 },
      { ...tick, price: Number.NaN },
      { ...tick, price: 8, is_snapshot: true },
    ]);
    expect(useRealtimeTickStore.getState().liveTicks[tick.symbol]?.price).toBe(12);
    expect(useRealtimeTickStore.getState().tickFlash[tick.symbol]).toBeUndefined();
  });
});

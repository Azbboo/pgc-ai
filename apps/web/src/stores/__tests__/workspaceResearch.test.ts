import { afterEach, describe, expect, it } from "vitest";
import { layoutPreferences } from "../layoutPreferences";
import { shanghaiDay, useResearchDrafts } from "../researchDrafts";
import { performLocalLogout, useAuthStore, useRealtimeTickStore, useTerminalStore } from "../useTerminalStore";

const first = { user_id: "one", username: "one", display_name: "一", role: "trader" };
afterEach(performLocalLogout);

describe("private workspace", () => {
  it("separates drafts by instrument and owner, preserving them on session renewal", () => {
    const { setAuth } = useAuthStore.getState();
    setAuth(first, null);
    const { update, remove } = useResearchDrafts.getState();
    update("AAA", { title: "研究甲" });
    update("BBB", { title: "研究乙" });
    update("AAA", { evidence: "证据" });
    setAuth({ ...first }, null);
    expect(useResearchDrafts.getState().bySymbol.AAA).toMatchObject({ title: "研究甲", evidence: "证据" });
    remove("AAA");
    expect(Object.keys(useResearchDrafts.getState().bySymbol)).toEqual(["BBB"]);
    setAuth({ ...first, user_id: "two" }, null);
    expect(useResearchDrafts.getState().bySymbol).toEqual({});
    update("AAA", { thesis: "个人记录" });
    performLocalLogout();
    expect(useResearchDrafts.getState().bySymbol).toEqual({});
  });

  it("stores presentation preferences without saving instruments, questions or capital to a layout", () => {
    useTerminalStore.setState({
      activeSymbol: "000001.SZ", usSelectedSymbol: "AAPL", sandboxCapitalWan: 936,
      pendingAgentQuestion: "个人记录", klinePeriod: "week", usSelectedExpiration: "2026-12-15",
    });
    const layout = layoutPreferences(useTerminalStore.getState());
    expect(layout.klinePeriod).toBe("week");
    for (const key of ["activeSymbol", "usSelectedSymbol", "sandboxCapitalWan", "pendingAgentQuestion", "recentSymbols"]) {
      expect(layout).not.toHaveProperty(key);
    }
    performLocalLogout();
    const cleared = useTerminalStore.getState();
    expect(cleared.usSelectedExpiration).toBeNull();
    expect(cleared.pendingAgentQuestion).toBeNull();
    expect(cleared.sandboxCapitalWan).toBe(useTerminalStore.getInitialState().sandboxCapitalWan);
    expect(cleared.activeSymbol).toBe(useTerminalStore.getInitialState().activeSymbol);
    expect(cleared.usSelectedSymbol).toBe(useTerminalStore.getInitialState().usSelectedSymbol);
  });

  it("shows task deadlines in Shanghai and never renders invalid dates", () => {
    expect(shanghaiDay("2026-12-04T16:00:00Z")).toBe("2026-12-05");
    expect(shanghaiDay("unknown")).toBe("—");
  });

  it("rejects stale and invalid updates within one batch and protects live prices from snapshots", () => {
    const tick = { symbol: "000001.SZ", price: 12, pct_chg: 1, vwap: 11.9, trade_date: "2026-12-04" };
    const { applyLiveTicks } = useRealtimeTickStore.getState();
    applyLiveTicks([tick, { ...tick, price: 10, trade_date: "2026-12-03" }]);
    applyLiveTicks([{ ...tick, price: 9, trade_date: undefined }, { ...tick, price: 0 },
      { ...tick, price: Number.NaN }, { ...tick, price: 8, is_snapshot: true }]);
    expect(useRealtimeTickStore.getState().liveTicks[tick.symbol]?.price).toBe(12);
    expect(useRealtimeTickStore.getState().tickFlash[tick.symbol]).toBeUndefined();
  });
});

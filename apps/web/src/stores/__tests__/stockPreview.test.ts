import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { updateStockList, usePendingList } from "@/lib/stockLists";
import { captureWorkspace, newTab, tabState } from "../workspaceTabs";
import { performLocalLogout, useTerminalStore, useAuthStore } from "../useTerminalStore";

const read = useTerminalStore.getState,
  set = useTerminalStore.setState;
const a = "600410.SH",
  b = "300502.SZ",
  c = "600519.SH";
const list = {
  title: "当前板块",
  items: [{ symbol: b }, { symbol: " 300502.sz " }, { symbol: "AAPL" }, { symbol: c }],
};
afterEach(() => {
  performLocalLogout();
  set(useTerminalStore.getInitialState());
  vi.restoreAllMocks();
});

describe("in-place stock preview", () => {
  it("does not rebind the parked chart, research or trade editor", () => {
    for (const view of ["watch", "research", "trade", "theme"] as const) {
      set({ activeView: view, activeSymbol: a, klinePeriod: "month", chartPlan: "old" });
      read().openQuickView(b, list);
      expect(read().quickViewQueue.map((x) => x.symbol)).toEqual([b, c]);
      read().stepQuickView(-1);
      expect(read()).toMatchObject({
        quickViewSymbol: c,
        activeSymbol: a,
        chartPlan: "old",
        klinePeriod: "month",
      });
      read().closeQuickView();
      expect(read()).toMatchObject({
        activeSymbol: a,
        quickViewQueue: [],
        quickViewIndex: -1,
        previewOrigin: null,
      });
    }
  });
  it("keeps the cutoff for the whole list, including wraparound and close", () => {
    set({ activeView: "screener", activeSymbol: a });
    const day = "2026-12-03";
    read().openQuickView(c, { ...list, day });
    read().stepQuickView(1);
    expect(read()).toMatchObject({ activeSymbol: b, quickViewDay: day, quickViewSymbol: b });
    expect(captureWorkspace(read()).activeSymbol).toBe(a);
    read().closeQuickView();
    expect(read()).toMatchObject({ activeSymbol: a, quickViewDay: null });
    read().openQuickView(c);
    read().stepQuickView(-1);
    expect(read()).toMatchObject({ quickViewSymbol: c, quickViewQueue: [], quickViewDay: null });
  });
  it("accepts only valid mainland codes and dates for the current market", () => {
    for (const code of ["", "US", "600410", "600410.NY", "ABC"]) read().openQuickView(code);
    read().openQuickView(b, { ...list, day: "2026-02-29" });
    expect(read().quickViewSymbol).toBeNull();
    set({ marketMode: "US" });
    read().openQuickView(c, list);
    expect(read().quickViewSymbol).toBeNull();
    set({ marketMode: "CN_A", hideResearch: true });
    read().openQuickView(c, { ...list, day: "2026-12-03" });
    expect(read().quickViewSymbol).toBeNull();
  });
  it("clears the queue when navigating away or opening a different sheet", () => {
    set({ activeView: "watch", activeSymbol: a });
    read().openQuickView(c, list);
    read().openFullWatch(c);
    expect(read()).toMatchObject({
      activeSymbol: c,
      quickViewSymbol: null,
      quickViewQueue: [],
      previewOrigin: null,
    });
    read().openQuickView(b, list);
    set(tabState(newTab(captureWorkspace(read()), 7)));
    expect(read()).toMatchObject({
      activeSymbol: c,
      quickViewSymbol: null,
      quickViewQueue: [],
      previewOrigin: null,
    });
  });
  it("ignores repeats and does not commit a late watch list response to another member", async () => {
    const auth = (id: string) =>
      useAuthStore.setState({
        authUser: { user_id: id, username: id, display_name: id, role: "member" },
        accessToken: id,
      });
    auth("first");
    set({ watchlistItems: [] });
    let finish!: (items: Awaited<ReturnType<typeof api.addWatchlist>>) => void;
    const add = vi.spyOn(api, "addWatchlist").mockImplementation(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        })
    );
    const pending = updateStockList("watch", b);
    await updateStockList("watch", b);
    expect(add).toHaveBeenCalledTimes(1);
    auth("second");
    const previous = read().watchlistItems;
    finish({
      groups: [],
      items: [
        {
          symbol: b,
          code: b.slice(0, 6),
          name: "乙",
          group_name: "自选",
          industry: "",
          price: null,
          chg: null,
          volMult: null,
          boards: 0,
        },
      ],
    });
    await pending;
    expect(read().watchlistItems).toBe(previous);
    expect(usePendingList.getState().watch).toBeUndefined();
  });
});

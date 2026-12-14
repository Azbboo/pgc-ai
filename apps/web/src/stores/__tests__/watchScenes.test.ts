import { afterEach, describe, expect, it } from "vitest";
import { performLocalLogout, useAuthStore, useTerminalStore } from "../useTerminalStore";
import { watchScene } from "../watchScenes";
import { captureWorkspace, newTab, remember, restoreDay, tabState } from "../workspaceTabs";

const read = useTerminalStore.getState;
const set = useTerminalStore.setState;
const seed = useTerminalStore.getInitialState();
const a = "600410.SH",
  b = "300502.SZ",
  c = "600519.SH";

afterEach(() => {
  performLocalLogout();
  set(seed);
});

describe("working views", () => {
  it("opens precisely the alerted plan after restoring the parked chart", () => {
    set({ activeSymbol: a, klinePeriod: "month", klineAdjustMode: "qfq", chartPlan: "recent" });
    read().setActiveView("trade");
    read().openFullWatch(b, { alertPlan: { id: "q", version: "saved" } });
    expect(read()).toMatchObject({
      activeSymbol: b,
      klinePeriod: "day",
      klineAdjustMode: "none",
      chartPlan: "book:q",
      chartAlertVersion: "saved",
      activeView: "watch",
      parkedWatch: null,
      previousView: "trade",
    });
    read().selectStock(c, false);
    expect(read().chartAlertVersion).toBeNull();
  });
  it("separates symbol, filter, cycle, price draft and overlays for the three chart workspaces", () => {
    set({
      activeSymbol: a,
      klinePeriod: "week",
      showBoll: true,
      showRiskSandbox: true,
      chartPlan: "p1",
      customPricesSymbol: a,
      customPricesPinned: true,
      customTrigPrice: 11,
      leftTab: "strong",
    });
    read().setListControls({ orders: { strong: { metric: "seal", ascending: false } } });
    read().selectWatchScene("auction");
    expect(read()).toMatchObject({ activeSymbol: a, mobileWatchPane: "list", chartLayoutMode: "single" });
    read().selectStock(b, false);
    read().setListControls({ mode: "broken_rebound", broken: "all" });
    set({ klinePeriod: "month", customPricesSymbol: b, customTrigPrice: 207, showBoll: false });
    expect(read().chartPlan).toBeNull();
    read().selectWatchScene("compare");
    expect(watchScene(read())).toBe("compare");
    expect(read().leftTab).toBe("strong");
    read().selectStock(c, false);
    read().selectWatchScene("quad");
    expect(read().quadSymbols).toContain(c);
    set({ klinePeriod: "day" });
    read().selectWatchScene("overview");
    expect(watchScene(read())).toBe("overview");
    set({ overviewDay: "2026-11-30" });
    read().selectWatchScene("single");
    expect(read()).toMatchObject({
      activeSymbol: a,
      klinePeriod: "week",
      showBoll: true,
      customTrigPrice: 11,
      chartPlan: "p1",
      leftTab: "strong",
      listControls: { orders: { strong: { metric: "seal" } } },
    });
    read().selectWatchScene("auction");
    expect(read()).toMatchObject({
      activeSymbol: b,
      klinePeriod: "month",
      customTrigPrice: 207,
      showBoll: false,
      chartPlan: null,
      listControls: { mode: "broken_rebound", broken: "all" },
    });
    read().selectWatchScene("compare");
    expect(read()).toMatchObject({
      activeSymbol: c,
      klinePeriod: "day",
      chartLayoutMode: "quad",
      overviewDay: "2026-11-30",
    });
  });

  it("restores the workbench after a local preview in a different section, respects an explicit chart request", () => {
    set({ activeSymbol: a, klinePeriod: "month", activeView: "watch" });
    read().setActiveView("theme");
    read().openQuickView(b);
    read().closeQuickView();
    read().setActiveView("trade");
    read().setKlinePeriod("day");
    read().syncViewFromRoute("watch");
    expect(read()).toMatchObject({ activeSymbol: a, klinePeriod: "month", parkedWatch: null });
    read().setActiveView("research");
    read().openFullWatch(b);
    expect(read()).toMatchObject({
      activeSymbol: b,
      klinePeriod: "month",
      activeView: "watch",
      previousView: "research",
    });
  });

  it("retains comparison and uses the chosen stock for expansion", () => {
    set({ activeSymbol: a, klinePeriod: "week", leftTab: "watchlist" });
    read().openDualCompare(b);
    read().setKlinePeriod("month");
    read().openFullWatch(b);
    expect(read()).toMatchObject({ activeSymbol: b, klinePeriod: "week", chartLayoutMode: "single" });
    read().selectWatchScene("compare");
    expect(read()).toMatchObject({
      activeSymbol: a,
      klinePeriod: "month",
      compareSymbol: b,
      chartLayoutMode: "dual",
    });
    read().setLeftTab("auction");
    expect(watchScene(read())).toBe("auction");
    read().setLeftTab("hot");
    expect(read()).toMatchObject({ leftTab: "hot", activeSymbol: b, chartLayoutMode: "single" });
  });

  it("keeps each tab's date by trading day after a window roll and clears transient actions", () => {
    const days = (...dates: string[]) => dates.map((iso) => ({ iso })) as typeof seed.rollingDays;
    set({
      activeSymbol: a,
      rollingDays: days("11", "12", "13"),
      dayIdx: 1,
      overviewDay: "11",
      pickMode: "trig",
      pendingAgentQuestion: "甲",
    });
    const saved = { id: 0, snapshot: captureWorkspace(read()), pinned: false };
    const next = newTab(saved.snapshot, 1);
    set(tabState(next));
    expect(read()).toMatchObject({
      sheetId: 1,
      pickMode: null,
      pendingAgentQuestion: null,
      overviewDay: null,
      watchScenes: {},
    });
    set({ activeSymbol: b, rollingDays: days("12", "13", "14"), dayIdx: 2, monitorRules: [] });
    set(tabState(saved));
    restoreDay(read(), saved.snapshot.historicalDay);
    expect(read()).toMatchObject({ sheetId: 0, activeSymbol: a, dayIdx: 0, overviewDay: "11" });
    restoreDay(read(), "11");
    expect(read().dayIdx).toBe(2);
    for (const field of [
      "accessToken",
      "agentMessages",
      "slots",
      "sopPicks",
      "monitorRules",
      "pendingAgentQuestion",
      "pickMode",
      "hideSymbols",
    ])
      expect(saved.snapshot).not.toHaveProperty(field);
  });

  it("does not reopen a transaction or repeat one-shot actions", () => {
    set({ activeView: "trade" });
    const sheet = { id: 0, snapshot: captureWorkspace(read()), pinned: false };
    expect(
      remember(sheet, {
        pathname: "/trade",
        search: "?book=paper&tab=plans&record=600410.SH&price=7&focusStock=600410.SH",
      }).search
    ).toBe("?tab=plans&focusStock=600410.SH&book=paper");
  });

  it("clears cached contexts on account change, including an already parked plan", () => {
    const { setAuth } = useAuthStore.getState();
    const member = { user_id: "one", username: "one", role: "trader", display_name: "甲" };
    setAuth(member, null);
    set({ sheetId: 2, activeSymbol: b, chartPlan: "personal" });
    read().setListControls({ group: "自选甲" });
    read().selectWatchScene("auction");
    read().setActiveView("trade");
    setAuth({ ...member, user_id: "two" }, null);
    expect(read()).toMatchObject({
      sheetId: 0,
      watchScenes: {},
      parkedWatch: null,
      chartPlan: null,
      listControls: { group: "全部" },
    });
  });
});

describe("reading positions and grid focus", () => {
  it("keeps an old window anchored by day and a live window pinned to the right edge", () => {
    const places = read().places;
    const rows = "ABCDEF".split("").map((iso) => ({ iso }));
    places.saveChart("day", rows, { from: 1, to: 4.25 });
    places.saveChart("week", rows, { from: 2, to: 7 });
    const next = rows.slice(1).concat({ iso: "G" });
    expect(places.chart("day", next)).toEqual({ from: 0, to: 3.25 });
    expect(places.chart("week", next)).toEqual({ from: 2, to: 7 });
    expect(places.chart("day", next.slice(4))).toBeNull();
    const other = newTab(captureWorkspace(read()), 42);
    expect(other.snapshot.places.chart("week", rows)).toBeNull();
  });

  it("swaps rather than duplicates a stock when selecting or replacing a tile", () => {
    set({ activeSymbol: a, compareSymbol: b, chartLayoutMode: "dual" });
    read().selectStock(b, false);
    expect(read()).toMatchObject({ activeSymbol: b, compareSymbol: a });
    read().setCompareSymbol(b);
    expect(read()).toMatchObject({ activeSymbol: a, compareSymbol: b });
    read().selectWatchScene("quad");
    read().setQuadSymbols([a, b, b, c]);
    expect(new Set(read().quadSymbols).size).toBe(4);
    read().setQuadSlot(0, b);
    expect(read().quadSymbols.slice(0, 3)).toEqual([b, a, c]);
    expect(read().activeSymbol).toBe(b);
    read().setQuadSlot(0, "000001.SZ");
    expect(read().activeSymbol).toBe("000001.SZ");
    read().loadIntoQuad(a, 2, true);
    expect(read().quadSymbols[2]).toBe(a);
    expect(new Set(read().quadSymbols).size).toBe(4);
  });
});

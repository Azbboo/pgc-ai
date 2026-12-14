import { afterEach, describe, expect, it } from "vitest";
import { returnToLab, type LabPlace } from "@/components/us/labPlace";
import { captureWorkspace, newTab, remember, tabState, windowHref } from "../workspaceTabs";
import { useTerminalStore } from "../useTerminalStore";

const state = useTerminalStore.getState,
  set = useTerminalStore.setState;
const day = "2026-12-18";
afterEach(() => set(useTerminalStore.getInitialState()));

describe("restoring market tabs", () => {
  it("restores dated peers in another sheet without carrying draft text or selecting someone else", () => {
    set({ activeView: "research", activeSymbol: "600410.SH" });
    const query =
      "?source=theme&sector=H01&level=CONCEPT&day=2026-12-04&symbol=600410.SH&peers=000012.SZ,600410.SH&metric=pct_chg&reason=mine";
    const saved = new URL(windowHref(captureWorkspace(state()), query), "http://localhost");
    expect(saved.searchParams.get("peers")).toBe("000012.SZ,600410.SH");
    expect(saved.searchParams.has("reason")).toBe(false);
    set({ activeSymbol: "600519.SH" });
    expect(windowHref(captureWorkspace(state()), query)).not.toContain("peers");
  });
  it("restores ticker, expiration and contract identity only, with no cached bids or order actions", () => {
    set({
      activeView: "us_options",
      marketMode: "US",
      usKlinePeriod: "week",
      usSelectedSymbol: "NVDA",
      usSelectedExpiration: day,
      usCycleFilter: "WEEKLY",
      usChainRange: "5",
      usPendingContract: "NVDA261218C00145000",
    });
    const snapshot = captureWorkspace(state());
    const sheet = { snapshot, id: 12, pinned: true };
    expect(snapshot).not.toHaveProperty("usSelectedContract");
    expect(snapshot).not.toHaveProperty("usLabDraft");
    const next = newTab(snapshot, 13);
    expect(next.snapshot.activeView).toBe("us_options");
    expect(next.snapshot.usPendingContract).toBeNull();
    set(tabState(next));
    state().setUsSelectedSymbol("AAPL");
    expect(state().usSelectedExpiration).toBeNull();
    set(tabState(sheet));
    expect(state()).toMatchObject({
      usSelectedSymbol: "NVDA",
      usKlinePeriod: "week",
      usSelectedExpiration: day,
      usCycleFilter: "WEEKLY",
      usChainRange: "5",
      usPendingContract: "NVDA261218C00145000",
      usSelectedContract: null,
    });
    state().setUsSelectedExpiration("2026-12-25");
    expect(state().usPendingContract).toBeNull();
  });
  it("keeps US inspection out of the mainland search history and chart", () => {
    set({ marketMode: "US", activeView: "us_stocks", usSelectedSymbol: "SPY", recentSymbols: [] });
    state().openQuickView("nvda", {
      title: "核心标的",
      items: [
        { symbol: "NVDA", usAccess: "core" },
        { symbol: "600519.SH" },
        { symbol: "nvda" },
        { symbol: "BRK-B", usAccess: "directory" },
      ],
    });
    state().stepQuickView(1);
    expect(state()).toMatchObject({
      quickViewSymbol: "BRK-B",
      quickViewIndex: 1,
      usSelectedSymbol: "SPY",
      recentSymbols: [],
    });
    state().setMarketMode("CN_A");
    expect(state()).toMatchObject({ quickViewQueue: [], quickViewSymbol: null });
  });
  it("filters one-time actions and data from links while preserving market and timing", () => {
    set({ activeView: "us_stocks", usSelectedSymbol: "NVDA" });
    const sheet = { snapshot: captureWorkspace(state()), id: 1, pinned: false };
    const url = "?zone=studies&us=NVDA&new=event&memo=abc&sum=1000";
    expect(remember(sheet, { pathname: "/us/stocks", search: url }).search).toBe("?zone=studies&us=NVDA");
    expect(windowHref(sheet.snapshot, url)).toBe("/us/stocks?zone=studies&us=NVDA");
    set({ activeView: "us_options", usSelectedExpiration: day });
    expect(windowHref(captureWorkspace(state()), url)).toBe("/us/options?us=NVDA&expiry=" + day);
    set({ activeView: "us_flow", usSelectedSymbol: "QQQ" });
    expect(windowHref(captureWorkspace(state()), url)).toBe("/us/flow?us=NVDA");
    expect(windowHref(captureWorkspace(state()), "")).toBe("/us/flow");
    set({ activeView: "research", activeSymbol: "600519.SH" });
    const href = windowHref(captureWorkspace(state()), "?symbol=600519.SH&cutoff=1&day=2026-12-03&job=4");
    expect(href).toBe("/research?symbol=600519.SH&day=2026-12-03&cutoff=1");
  });
  it("keeps manually edited legs as assumptions, discards them when the symbol changes or a new draft arrives", () => {
    const place: LabPlace = {
      underlying: "NVDA",
      expiration: day,
      strategyName: "推演",
      preset: "CUSTOM",
      spotShiftPct: 1,
      ivShiftPct: 2,
      dteOffset: 0,
      edited: [
        {
          id: "1",
          underlying: "NVDA",
          occ_symbol: "NVDA261218C00145000",
          option_type: "call",
          side: "BUY",
          strike: 145,
          expiration: day,
          contracts: 1,
          entry_price: 1.15,
          iv: 0.32,
          dte: 5,
        },
      ],
    };
    expect(returnToLab(place, "AAPL", false)).toBeNull();
    expect(returnToLab(place, "NVDA", true)).toBeNull();
    expect(returnToLab(place, "NVDA", false)?.edited?.[0]).toMatchObject({
      entry_price: 1.15,
      assumed: true,
    });
    expect(place.edited?.[0].assumed).toBeUndefined();
  });
});

it("工作页保留回看日、周期、筛选和任务，外开窗口不带私人任务", () => {
  const symbol = "600410.SH";
  set({ activeView: "research", activeSymbol: symbol });
  const snap = () => ({ id: 1, pinned: false, snapshot: captureWorkspace(state()) });
  const search =
    "?symbol=" +
    symbol +
    "&day=2026-12-04&cutoff=1&reviewAt=2026-11-26&cycle=trend&bookScope=all&bookPeriod=short&term=私人文字";
  const remembered = remember(snap(), { pathname: "/research", search }).search;
  const parsed = new URLSearchParams(remembered);
  expect(parsed.get("reviewAt")).toBe("2026-11-26");
  expect(parsed.get("cycle")).toBe("trend");
  expect(parsed.get("bookPeriod")).toBe("short");
  expect(parsed.get("bookScope")).toBe("all");
  expect(parsed.has("term")).toBe(false);
  expect(windowHref(captureWorkspace(state()), search.replace("11-26", "12-05"))).not.toContain("reviewAt");
  set({ activeSymbol: "600411.SH" });
  expect(windowHref(captureWorkspace(state()), search)).not.toContain("cycle");
  set({ activeView: "agent" });
  const task = "?mode=study&job=" + "a".repeat(32) + "&version=3";
  expect(remember(snap(), { pathname: "/agent", search: task }).search).toBe(task);
  expect(windowHref(captureWorkspace(state()), task)).toBe("/agent?mode=study");
});

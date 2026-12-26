import { afterEach, describe, expect, it } from "vitest";
import { captureWorkspace, newTab, remember, tabState, windowHref } from "../workspaceTabs";
import { useTerminalStore } from "../useTerminalStore";

const state = useTerminalStore.getState,
  set = useTerminalStore.setState;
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

  it("opens a fresh watch sheet and restores prior watch state cleanly", () => {
    set({ activeView: "review", activeSymbol: "600410.SH" });
    const snapshot = captureWorkspace(state());
    const sheet = { snapshot, id: 12, pinned: true };
    const next = newTab(snapshot, 13);
    expect(next.snapshot.activeView).toBe("watch");
    set(tabState(next));
    expect(state().activeView).toBe("watch");
    set(tabState(sheet));
    expect(state()).toMatchObject({ activeView: "review", activeSymbol: "600410.SH", marketMode: "CN_A" });
  });

  it("filters one-time actions and data from links while preserving market and timing", () => {
    set({ activeView: "research", activeSymbol: "600519.SH" });
    const href = windowHref(captureWorkspace(state()), "?symbol=600519.SH&cutoff=1&day=2026-12-03&job=4");
    expect(href).toBe("/research?symbol=600519.SH&day=2026-12-03&cutoff=1");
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

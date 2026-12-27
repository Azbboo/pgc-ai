import { afterEach, describe, expect, it } from "vitest";
import { captureWorkspace, newTab, remember, tabState, windowHref } from "../workspaceTabs";
import { useTerminalStore } from "../useTerminalStore";

const state = useTerminalStore.getState,
  set = useTerminalStore.setState;
afterEach(() => set(useTerminalStore.getInitialState()));

describe("restoring market tabs", () => {
  it("restores dated peers in theme without carrying draft text", () => {
    set({ activeView: "theme", activeSymbol: "600410.SH" });
    const query =
      "?sector=H01&level=CONCEPT&day=2026-12-04&peers=000012.SZ,600410.SH&metric=pct_chg&reason=mine";
    const saved = new URL(windowHref(captureWorkspace(state()), query), "http://localhost");
    expect(saved.searchParams.get("peers")).toBe("000012.SZ,600410.SH");
    expect(saved.searchParams.has("reason")).toBe(false);
    expect(saved.searchParams.get("day")).toBe("2026-12-04");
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

  it("preserves panorama panel params and strips one-time personal query params in new windows", () => {
    set({ activeView: "theme", activeSymbol: "600519.SH" });
    expect(windowHref(captureWorkspace(state()), "?panel=atlas&track=humanoid_robot&part=motor")).toBe(
      "/theme?panel=atlas&track=humanoid_robot&part=motor"
    );
    set({ activeView: "agent" });
    const snap = () => ({ id: 1, pinned: false, snapshot: captureWorkspace(state()) });
    expect(remember(snap(), { pathname: "/agent", search: "?tab=feed&q=芯片" }).search).toBe(
      "?tab=feed&q=%E8%8A%AF%E7%89%87"
    );
    expect(windowHref(captureWorkspace(state()), "?tab=feed&q=芯片")).toBe("/agent?tab=feed");
  });
});

import { describe, expect, it } from "vitest";
import { validTicker } from "@/lib/routes";
import { canFollow, readGroupValue } from "@/hooks/useWindowGroup";
import { captureDisplay, compareDisplays, applyDisplay } from "../workspaceSnapshot";
import { useTerminalStore } from "../useTerminalStore";

describe("工作台布局与窗口", () => {
  const state = useTerminalStore.getInitialState();
  it("only round trips allowed presentation options", () => {
    const source = {
      ...state,
      hideIdentity: true,
      hideResearch: true,
      privacyMode: true,
      activeSymbol: "600519.SH",
      professional: true,
    };
    const snapshot = captureDisplay(source);
    expect(JSON.stringify(snapshot)).not.toContain("600519.SH");
    const restored = applyDisplay(state, {
      ...snapshot,
      ...{ activeSymbol: "600519.SH", setActiveView: false },
    });
    expect(restored.professional).toBe(true);
    for (const key of [
      "activeSymbol",
      "setActiveView",
      "hideIdentity",
      "hideResearch",
      "privacyMode",
      "windowGroup",
    ]) {
      expect(restored).not.toHaveProperty(key);
    }
    expect(compareDisplays(captureDisplay(state), snapshot)).toEqual(["工作模式"]);
    expect(
      applyDisplay(state, {
        density: "standard",
        professional: false,
        fontLevel: "normal",
        usKlinePeriod: "day",
        usCycleFilter: "ALL",
        usRightTab: "copilot",
        usShowGexOverlay: true,
      })
    ).toEqual({});
  });
  it("blocks other markets, invalid groups, dialogs and past sessions", () => {
    expect(validTicker("600519.SH", "CN_A")).toBe(true);
    expect(validTicker("600519.SH", "US")).toBe(false);
    expect(validTicker("BRK.B", "US")).toBe(true);
    expect(validTicker("NVDA  270116C00200000", "US")).toBe(false);
    expect(readGroupValue("other")).toBe("off");
    expect(canFollow({ ...state, activeView: "watch", dayIdx: -2 })).toBe(false);
    expect(canFollow({ ...state, activeView: "watch", settingsModalOpen: true })).toBe(false);
    expect(canFollow({ ...state, activeView: "watch", settingsModalOpen: false })).toBe(true);
  });
});

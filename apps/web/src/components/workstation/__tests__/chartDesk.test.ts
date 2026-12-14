import { afterEach, describe, expect, it } from "vitest";
import { initialBarWindow } from "@/lib/klineHelpers";
import { useTerminalStore } from "@/stores/useTerminalStore";

const initial = useTerminalStore.getState();

afterEach(() => {
  useTerminalStore.setState(initial);
});

describe("chart viewport and mobile pane navigation", () => {
  it("keeps the latest bar visible and leaves space at the right edge on both screen sizes", () => {
    const small = initialBarWindow(250, 350);
    const large = initialBarWindow(250, 900);
    expect(small.from).toBeGreaterThan(large.from);
    for (const range of [small, large]) {
      expect(range.from).toBeGreaterThan(0);
      expect(range.to).toBeGreaterThan(249);
    }
  });

  it("keeps a finite, nonempty range for a hidden panel and a short series", () => {
    for (const count of [0, 1, 8]) {
      const range = initialBarWindow(count, 0);
      expect(range.from).toBeLessThanOrEqual(0);
      expect(range.to).toBeGreaterThan(count - 1);
      expect(Number.isFinite(range.to)).toBe(true);
    }
  });

  it("opens the chart even when the user reselects the current stock", () => {
    initial.setMobileWatchPane("list");
    initial.selectStock(initial.activeSymbol, false);
    expect(useTerminalStore.getState().mobileWatchPane).toBe("chart");
    initial.setRightTab("rules");
    expect(useTerminalStore.getState().mobileWatchPane).toBe("assistant");
    initial.openDualCompare("300502.SZ");
    expect(useTerminalStore.getState()).toMatchObject({ mobileWatchPane: "chart", chartLayoutMode: "dual" });
  });

  it("routes targeted questions to the assistant and price plans to the chart", () => {
    initial.setFocusMode(true);
    initial.openFullWatch("600410.SH", { question: "近期成交额如何？" });
    expect(useTerminalStore.getState()).toMatchObject({
      mobileWatchPane: "assistant",
      focusMode: false,
      rightPaneCollapsed: false,
      pendingAgentQuestion: "近期成交额如何？",
    });
    initial.syncPriceRulerToSandbox("600410.SH", { trig: 10, stop: 9, target: 12 });
    expect(useTerminalStore.getState()).toMatchObject({
      mobileWatchPane: "chart",
      showRiskSandbox: true,
      customPricesPinned: true,
      customStopPrice: 9,
    });
  });
});

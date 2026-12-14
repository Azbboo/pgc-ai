import { afterEach, describe, expect, it, vi } from "vitest";
import { getThemeColors } from "../themeColors";

describe("getThemeColors", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it.each([
    ["midnight", "#12161d", "#08090c", "#12161d", "#1a1f29", "#f2f4f8", "#909bad"],
    ["oled", "#08090c", "#000000", "#08090c", "#12151c", "#f2f4f8", "#909bad"],
    ["daylight", "#ffffff", "#f4f5f7", "#ffffff", "#eef0f4", "#111827", "#5a6372"],
  ] as const)("无页面样式时使用 %s 对应的画布与面板色", (theme, chartBg, bgApp, panelBg, subtleBg, ink1, ink2) => {
    const palette = getThemeColors(theme);
    expect(palette).toMatchObject({ chartBg, bgApp, panelBg, subtleBg, ink1, ink2 });
    expect(palette.optic).toBe(theme === "daylight" ? "#0f4c81" : "#38bdf8");
    expect(palette.opticRgba(0.4)).toBe(
      theme === "daylight" ? "rgba(15, 76, 129, 0.4)" : "rgba(56, 189, 248, 0.4)"
    );
  });

  it("画布优先读取当前主题色，兼容空格分隔的颜色通道并跳过无效通道", () => {
    const vars: Record<string, string> = {
      "--chart-bg": " #080a11 ",
      "--optic": "#123456",
      "--optic-rgb": "18 52 86",
      "--gold": "#d99a33",
      "--gold-rgb": "217 154 51",
    };
    vi.stubGlobal("document", { documentElement: { getAttribute: () => null } });
    vi.stubGlobal("window", {
      getComputedStyle: () => ({ getPropertyValue: (name: string) => vars[name] ?? "" }),
    });
    const palette = getThemeColors();
    expect(palette).toMatchObject({ chartBg: "#080a11", optic: "#123456" });
    expect(palette.opticRgba(0.5)).toBe("rgba(18, 52, 86, 0.5)");
    expect(palette.gold).toBe("#d99a33");
    expect(palette.goldRgba(0.5)).toBe("rgba(217, 154, 51, 0.5)");
    vars["--optic-rgb"] = "18 ? 86";
    expect(getThemeColors().opticRgba(0.5)).toBe("rgba(56, 189, 248, 0.5)");
    expect(getThemeColors("oled").chartBg).toBe("#08090c");
  });

  it("returns red-up / green-down defaults for midnight and daylight", () => {
    const midRed = getThemeColors("midnight", "red-up");
    expect(midRed.up).toBe("#f23645");
    expect(midRed.down).toBe("#089981");
    expect(midRed.upRgba(0.5)).toBe("rgba(242, 54, 69, 0.5)");
    expect(midRed.downRgba(0.5)).toBe("rgba(8, 153, 129, 0.5)");

    const dayRed = getThemeColors("daylight", "red-up");
    expect(dayRed.isLight).toBe(true);
    expect(dayRed.up).toBe("#e11d48");
    expect(dayRed.down).toBe("#059669");
  });

  it("swaps up and down tokens cleanly when colorScheme is green-up", () => {
    const midGreen = getThemeColors("midnight", "green-up");
    expect(midGreen.up).toBe("#089981");
    expect(midGreen.down).toBe("#f23645");
    expect(midGreen.upRgba(0.25)).toBe("rgba(8, 153, 129, 0.25)");
    expect(midGreen.downRgba(0.25)).toBe("rgba(242, 54, 69, 0.25)");

    const dayGreen = getThemeColors("daylight", "green-up");
    expect(dayGreen.up).toBe("#059669");
    expect(dayGreen.down).toBe("#e11d48");
    expect(dayGreen.upRgba(0.4)).toBe("rgba(5, 150, 105, 0.4)");
    expect(dayGreen.downRgba(0.4)).toBe("rgba(225, 29, 72, 0.4)");
  });
});

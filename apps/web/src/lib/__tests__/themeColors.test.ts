import { afterEach, describe, expect, it, vi } from "vitest";
import { DARK_THEMES, LIGHT_THEMES, OPTIC_THEMES, isDarkTheme, isLightTheme, isOpticTheme, normalizeOpticTheme } from "../themeRegistry";
import { getThemeColors } from "../themeColors";

describe("getThemeColors", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("注册表按深色五套、浅色三套排列，拒绝异常值和原型键", () => {
    expect(DARK_THEMES).toEqual(["midnight", "oled", "amber", "abyss", "slate"]);
    expect(LIGHT_THEMES).toEqual(["daylight", "paper", "celadon"]);
    expect(OPTIC_THEMES).toEqual([...DARK_THEMES, ...LIGHT_THEMES]);
    for (const value of [null, undefined, 1, [], {}, "__proto__", "constructor", "unknown"]) {
      expect(isOpticTheme(value)).toBe(false);
      expect(isDarkTheme(value)).toBe(false);
      expect(isLightTheme(value)).toBe(false);
      expect(normalizeOpticTheme(value)).toBe("midnight");
    }
  });

  it.each([
    ["midnight", false, "#12161d", "#08090c", "#1a1f29", "#f2f4f8", "#909bad", "#38bdf8"],
    ["oled", false, "#08090c", "#000000", "#12151c", "#f2f4f8", "#909bad", "#38bdf8"],
    ["amber", false, "#161310", "#0c0a08", "#211d18", "#f5f1e8", "#a69b8d", "#38bdf8"],
    ["abyss", false, "#0d1627", "#060c18", "#152238", "#edf4ff", "#91a7c7", "#60a5fa"],
    ["slate", false, "#17191e", "#101114", "#22252c", "#f3f4f6", "#9ca3af", "#60a5fa"],
    ["daylight", true, "#ffffff", "#f7f9fc", "#f1f5f9", "#0f172a", "#526071", "#2563eb"],
    ["paper", true, "#fbf9f4", "#f3eee4", "#eae3d5", "#1c1917", "#5c5449", "#0f4c81"],
    ["celadon", true, "#f7fbf9", "#ebf2ee", "#dfeae4", "#10221e", "#465e58", "#0369a1"],
  ] as const)("%s 在服务端和切换首帧保持画布色与明暗一致", (theme, light, panelBg, bgApp, subtleBg, ink1, ink2, optic) => {
    expect(isLightTheme(theme)).toBe(light);
    expect(isDarkTheme(theme)).toBe(!light);
    const palette = getThemeColors(theme);
    expect(palette).toMatchObject({ isLight: light, chartBg: panelBg, bgApp, panelBg, subtleBg, ink1, ink2, optic });
    const rgb = panelBg.slice(1).match(/../g)!.map((hex) => parseInt(hex, 16)).join(", ");
    expect(palette.tooltipBg).toContain(rgb);
    expect(palette.pillBg).toContain(rgb);
    const staleStyle = vi.fn();
    vi.stubGlobal("document", { documentElement: { getAttribute: () => "previous" } });
    vi.stubGlobal("window", { getComputedStyle: staleStyle });
    const duringSwitch = getThemeColors(theme);
    expect(staleStyle).not.toHaveBeenCalled();
    expect(duringSwitch).toMatchObject({ chartBg: panelBg, bgApp, optic, grid: palette.grid, tooltipBg: palette.tooltipBg });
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
    expect(dayRed.down).toBe("#047857");
  });

  it("swaps up and down tokens cleanly when colorScheme is green-up", () => {
    const midGreen = getThemeColors("midnight", "green-up");
    expect(midGreen.up).toBe("#089981");
    expect(midGreen.down).toBe("#f23645");
    expect(midGreen.upRgba(0.25)).toBe("rgba(8, 153, 129, 0.25)");
    expect(midGreen.downRgba(0.25)).toBe("rgba(242, 54, 69, 0.25)");

    const dayGreen = getThemeColors("daylight", "green-up");
    expect(dayGreen.up).toBe("#047857");
    expect(dayGreen.down).toBe("#e11d48");
    expect(dayGreen.upRgba(0.4)).toBe("rgba(4, 120, 87, 0.4)");
    expect(dayGreen.downRgba(0.4)).toBe("rgba(225, 29, 72, 0.4)");
  });
});

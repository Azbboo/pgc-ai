import { afterEach, describe, expect, it, vi } from "vitest";
import { DARK_THEMES, LIGHT_THEMES, OPTIC_THEMES, isDarkTheme, isLightTheme, isOpticTheme, normalizeOpticTheme } from "../themeRegistry";
import { getThemeColors, normalizeCanvasColor } from "../themeColors";

describe("getThemeColors", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("注册表按深色四套、浅色三套排列，拒绝异常值和原型键", () => {
    expect(DARK_THEMES).toEqual(["midnight", "oled", "amber", "console"]);
    expect(LIGHT_THEMES).toEqual(["daylight", "paper", "celadon"]);
    expect(OPTIC_THEMES).toEqual([...DARK_THEMES, ...LIGHT_THEMES]);
    expect(normalizeOpticTheme("abyss")).toBe("midnight");
    expect(normalizeOpticTheme("slate")).toBe("oled");
    expect(isOpticTheme("slate")).toBe(false);
    expect(isOpticTheme("abyss")).toBe(false);
    for (const value of [null, undefined, 1, [], {}, "__proto__", "constructor", "unknown"]) {
      expect(isOpticTheme(value)).toBe(false);
      expect(isDarkTheme(value)).toBe(false);
      expect(isLightTheme(value)).toBe(false);
      expect(normalizeOpticTheme(value)).toBe("midnight");
    }
  });

  it.each([
    ["midnight", false, "#12161d", "#08090c", "#1a1f29", "#f2f4f8", "#909bad", "#38bdf8"],
    ["oled", false, "#07080a", "#000000", "#111318", "#f2f4f8", "#909bad", "#38bdf8"],
    ["amber", false, "#15120e", "#0c0a08", "#201b15", "#f6f1e6", "#aa9e8d", "#38bdf8"],
    ["console", false, "#16181c", "#0e1012", "#202328", "#f3f5f8", "#9aa2ad", "#38c6f4"],
    ["daylight", true, "#ffffff", "#eaf0f7", "#eef3f8", "#0f172a", "#4e5d70", "#2563eb"],
    ["paper", true, "#faf6ee", "#f2ebe0", "#e9e0d0", "#1c1917", "#5c5449", "#0f4c81"],
    ["celadon", true, "#f6faf8", "#e7f0eb", "#dce9e2", "#10221e", "#465e58", "#0369a1"],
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

  it("工业控台反转涨跌时保留冷银网格、橙色均价与青蓝分时", () => {
    const fixed = {
      grid: "rgba(220, 226, 234, 0.075)", gold: "#fb923c", optic: "#38c6f4",
      purple: "#c084fc", tooltipBody: "#cbd5e1",
    };
    expect(getThemeColors("console")).toMatchObject({ ...fixed, up: "#ff4757", down: "#12b886" });
    expect(getThemeColors("console", "green-up")).toMatchObject({ ...fixed, up: "#12b886", down: "#ff4757" });
  });

  it.each(OPTIC_THEMES)("%s 半透明表面合成为实色，日 K 轴标不接收斜杠颜色", (theme) => {
    const base = getThemeColors(theme);
    const triplet = (hex: string) => hex.slice(1).match(/../g)!.map((pair) => parseInt(pair, 16)).join(" ");
    const panel = triplet(base.panelBg);
    const subtle = triplet(base.subtleBg);
    const vars: Record<string, string> = {
      "--bg-app": "rgb(" + triplet(base.bgApp) + " / 100%)",
      "--chart-bg": "rgb(" + panel + " / 80%)",
      "--bg-panel": "rgb(" + panel + " / " + (base.isLight ? "88%" : ".78") + ")",
      "--bg-subtle": "rgb(" + subtle + " / " + (base.isLight ? "88%" : ".74") + ")",
      "--up": "rgb(" + triplet(base.up) + ")",
      "--down": "rgba(" + base.downRgb + ", 1)",
      "--optic": "invalid",
    };
    vi.stubGlobal("document", { documentElement: { getAttribute: (key: string) => key === "data-optic" ? theme : null } });
    vi.stubGlobal("window", { getComputedStyle: () => ({ getPropertyValue: (key: string) => vars[key] ?? "" }) });
    const pal = getThemeColors(theme);
    for (const key of ["bgApp", "chartBg", "panelBg", "subtleBg", "up", "down", "gold", "optic", "purple"] as const) {
      expect(pal[key]).toMatch(/^#[0-9a-f]{6}$/);
    }
    expect(pal).toMatchObject({ up: base.up, down: base.down, optic: base.optic });
    const composite = (rgb: string, opacity: number) => {
      const app = triplet(base.bgApp).split(" ").map(Number);
      return rgb.split(" ").map((c, i) => Math.round(app[i] + (Number(c) - app[i]) * opacity)).join(" ");
    };
    expect(triplet(pal.chartBg)).toBe(composite(panel, 0.8));
    expect(triplet(pal.panelBg)).toBe(composite(panel, base.isLight ? 0.88 : 0.78));
    expect(triplet(pal.subtleBg)).toBe(composite(subtle, base.isLight ? 0.88 : 0.74));
  });

  it.each(["red-up", "green-up"] as const)("冰川悬浮 %s 只给外壳叠色，十字线标签使用实色", (scheme) => {
    const vars: Record<string, string> = {
      "--bg-app": "#eaf0f7", "--panel-bg": "rgb(255 255 255 / 88%)",
      "--bg-panel": "#ffffff", "--chart-bg": "#ffffff", "--bg-subtle": "rgb(238 243 248 / 88%)",
    };
    vi.stubGlobal("document", { documentElement: { getAttribute: (key: string) => key === "data-optic" ? "daylight" : scheme } });
    vi.stubGlobal("window", { getComputedStyle: () => ({ getPropertyValue: (key: string) => vars[key] ?? "" }) });
    expect(getThemeColors("daylight", scheme)).toMatchObject({
      panelBg: "#ffffff", chartBg: "#ffffff", subtleBg: "#eef3f8",
    });
    expect(normalizeCanvasColor(vars["--panel-bg"], "#ffffff", vars["--bg-app"])).toBe("#fcfdfe");
    expect(normalizeCanvasColor("#ffffff80", "#abcdef", "invalid")).toBe("#abcdef");
  });

  it("兼容旧式颜色、百分比与透明度，无效分量回退到主题色", () => {
    const parse = (value: string) => normalizeCanvasColor(value, "#123456");
    expect(parse("#FED")).toBe("#ffeedd");
    expect(parse("rgb(16, 34, 30)")).toBe("#10221e");
    expect(parse("rgb(16 34 30 / 88%)")).toBe("rgba(16, 34, 30, 0.88)");
    expect(parse("rgba(33,29,24,.74)")).toBe("rgba(33, 29, 24, 0.74)");
    expect(normalizeCanvasColor("#ffffff80", "#123456", "#000000")).toBe("#808080");
    for (const value of ["#ff", "rgb(1 / 4)", "rgb(256 0 1)", "rgb(0 1 2 / 101%)", "rgb(1, 2, 3 / .4)"]) {
      expect(parse(value)).toBe("#123456");
    }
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
    expect(getThemeColors("oled").chartBg).toBe("#07080a");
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

import type { ColorScheme, OpticTheme } from "@/types/core";

export interface ThemePalette {
  isLight: boolean;
  opticTheme: OpticTheme;
  colorScheme: ColorScheme;
  up: string;
  down: string;
  upRgb: string;
  downRgb: string;
  upLight: string;
  upDeep: string;
  downLight: string;
  downDeep: string;
  gold: string;
  goldLight: string;
  goldDeep: string;
  optic: string;
  opticLight: string;
  opticDeep: string;
  purple: string;
  bgApp: string;
  chartBg: string;
  panelBg: string;
  subtleBg: string;
  ink1: string;
  ink2: string;
  grid: string;
  zeroLine: string;
  axisText: string;
  crosshair: string;
  frameStroke: string;
  pillBg: string;
  pillStroke: string;
  tooltipBg: string;
  tooltipBorder: string;
  tooltipText: string;
  tooltipBody: string;
  upRgba: (alpha: number) => string;
  downRgba: (alpha: number) => string;
  goldRgba: (alpha: number) => string;
  opticRgba: (alpha: number) => string;
  purpleRgba: (alpha: number) => string;
}

const RED_MIDNIGHT = {
  up: "#f23645",
  upRgb: "242, 54, 69",
  upLight: "#ff6b78",
  upDeep: "#a81322",
  down: "#089981",
  downRgb: "8, 153, 129",
  downLight: "#2dd4bf",
  downDeep: "#065f46",
};

const RED_DAYLIGHT = {
  up: "#e11d48",
  upRgb: "225, 29, 72",
  upLight: "#fb7185",
  upDeep: "#9f1239",
  down: "#059669",
  downRgb: "5, 150, 105",
  downLight: "#34d399",
  downDeep: "#065f46",
};

// Match tokens.css when rendering without a DOM or switching themes before the DOM updates.
const SURFACES = {
  midnight: {
    chartBg: "#0e121a", bgApp: "#06080d", panelBg: "#0e121a", subtleBg: "#151b26",
    ink1: "#eef2f8", ink2: "#8c9bb3",
  },
  oled: {
    chartBg: "#050609", bgApp: "#000000", panelBg: "#07080c", subtleBg: "#11131a",
    ink1: "#eef2f8", ink2: "#8d9ab0",
  },
  daylight: {
    chartBg: "#ffffff", bgApp: "#eef1f5", panelBg: "#ffffff", subtleBg: "#f1f4f9",
    ink1: "#0f172a", ink2: "#52627a",
  },
};

function rgbTripletToComma(raw: string, fallback: string): string {
  const parts = raw.trim().split(/[\s,]+/).filter(Boolean);
  if (parts.length === 3 && parts.every((p) => Number.isFinite(Number(p)))) {
    return `${parts[0]}, ${parts[1]}, ${parts[2]}`;
  }
  return fallback;
}

function readCssVar(styles: CSSStyleDeclaration | null, name: string, fallback: string): string {
  if (!styles) return fallback;
  const val = styles.getPropertyValue(name).trim();
  return val || fallback;
}

export function getThemeColors(
  opticTheme: OpticTheme = "midnight",
  colorScheme: ColorScheme = "red-up"
): ThemePalette {
  const isLight = opticTheme === "daylight";
  const basePair = isLight ? RED_DAYLIGHT : RED_MIDNIGHT;

  const fallbackUp = colorScheme === "green-up" ? basePair.down : basePair.up;
  const fallbackDown = colorScheme === "green-up" ? basePair.up : basePair.down;
  const fallbackUpRgb = colorScheme === "green-up" ? basePair.downRgb : basePair.upRgb;
  const fallbackDownRgb = colorScheme === "green-up" ? basePair.upRgb : basePair.downRgb;
  const upLight = colorScheme === "green-up" ? basePair.downLight : basePair.upLight;
  const upDeep = colorScheme === "green-up" ? basePair.downDeep : basePair.upDeep;
  const downLight = colorScheme === "green-up" ? basePair.upLight : basePair.downLight;
  const downDeep = colorScheme === "green-up" ? basePair.upDeep : basePair.downDeep;

  let styles: CSSStyleDeclaration | null = null;
  if (typeof document !== "undefined" && typeof window !== "undefined") {
    const root = document.documentElement;
    const domOptic = root.getAttribute("data-optic") || "midnight";
    const domScheme = root.getAttribute("data-color-scheme") || "red-up";
    if (domOptic === opticTheme && domScheme === colorScheme) {
      styles = window.getComputedStyle(root);
    }
  }

  const up = readCssVar(styles, "--up", fallbackUp);
  const down = readCssVar(styles, "--down", fallbackDown);
  const upRgb = rgbTripletToComma(readCssVar(styles, "--up-rgb", fallbackUpRgb), fallbackUpRgb);
  const downRgb = rgbTripletToComma(readCssVar(styles, "--down-rgb", fallbackDownRgb), fallbackDownRgb);
  const gold = readCssVar(styles, "--gold", isLight ? "#b45309" : "#f59e0b");
  const optic = readCssVar(styles, "--optic", isLight ? "#0284c7" : "#38bdf8");
  const purple = readCssVar(styles, "--purple", isLight ? "#9333ea" : "#c084fc");
  const fallback = SURFACES[opticTheme] ?? SURFACES.midnight;
  const chartBg = readCssVar(styles, "--chart-bg", fallback.chartBg);
  const bgApp = readCssVar(styles, "--bg-app", fallback.bgApp);
  const panelBg = readCssVar(styles, "--bg-panel", fallback.panelBg);
  const subtleBg = readCssVar(styles, "--bg-subtle", fallback.subtleBg);
  const ink1 = readCssVar(styles, "--ink-1", fallback.ink1);
  const ink2 = readCssVar(styles, "--ink-2", fallback.ink2);

  const fallbackGoldRgb = isLight ? "180, 83, 9" : "245, 158, 11";
  const goldRgb = rgbTripletToComma(readCssVar(styles, "--gold-rgb", fallbackGoldRgb), fallbackGoldRgb);
  const fallbackOpticRgb = isLight ? "2, 132, 199" : "56, 189, 248";
  const opticRgb = rgbTripletToComma(readCssVar(styles, "--optic-rgb", fallbackOpticRgb), fallbackOpticRgb);
  const purpleRgb = isLight ? "147, 51, 234" : "192, 132, 252";

  return {
    isLight,
    opticTheme,
    colorScheme,
    up,
    down,
    upRgb,
    downRgb,
    upLight,
    upDeep,
    downLight,
    downDeep,
    gold,
    goldLight: isLight ? "#fbbf24" : "#fde68a",
    goldDeep: isLight ? "#92400e" : "#b45309",
    optic,
    opticLight: isLight ? "#38bdf8" : "#93e2ff",
    opticDeep: isLight ? "#075985" : "#0369a1",
    purple,
    bgApp,
    chartBg,
    panelBg,
    subtleBg,
    ink1,
    ink2,
    grid: isLight ? "rgba(15, 23, 42, 0.06)" : "rgba(148, 163, 184, 0.085)",
    zeroLine: isLight ? "rgba(15, 23, 42, 0.22)" : "rgba(148, 163, 184, 0.28)",
    axisText: ink2,
    crosshair: isLight ? "rgba(15, 23, 42, 0.34)" : "rgba(226, 232, 240, 0.38)",
    frameStroke: isLight ? "rgba(15, 23, 42, 0.1)" : "rgba(148, 163, 184, 0.14)",
    pillBg: isLight ? "rgba(255, 255, 255, 0.92)" : "rgba(12, 18, 30, 0.88)",
    pillStroke: isLight ? "rgba(15, 23, 42, 0.12)" : "rgba(148, 163, 184, 0.22)",
    tooltipBg: isLight ? "rgba(255, 255, 255, 0.96)" : "rgba(9, 13, 22, 0.95)",
    tooltipBorder: isLight ? "rgba(15, 23, 42, 0.14)" : "rgba(148, 163, 184, 0.24)",
    tooltipText: ink1,
    tooltipBody: isLight ? "#334155" : "#cbd5e1",
    upRgba: (alpha: number) => `rgba(${upRgb}, ${alpha})`,
    downRgba: (alpha: number) => `rgba(${downRgb}, ${alpha})`,
    goldRgba: (alpha: number) => `rgba(${goldRgb}, ${alpha})`,
    opticRgba: (alpha: number) => `rgba(${opticRgb}, ${alpha})`,
    purpleRgba: (alpha: number) => `rgba(${purpleRgb}, ${alpha})`,
  };
}

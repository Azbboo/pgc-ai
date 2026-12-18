import type { ColorScheme, OpticTheme } from "@/types/core";
import { isLightTheme, normalizeOpticTheme, THEME_META } from "./themeRegistry";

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

// App, chart panel and gold are already part of the swatch registry.
// Keep the remaining canvas defaults in sync with tokens.css for SSR and theme changes.
const SURFACES = {
  midnight: {
    subtle: "#1a1f29", ink1: "#f2f4f8", ink2: "#909bad", line: "212, 222, 238",
    red: "#f23645", green: "#089981", optic: "#38bdf8", purple: "#c084fc", tooltipBody: "#cbd5e1",
  },
  oled: {
    subtle: "#12151c", ink1: "#f2f4f8", ink2: "#909bad", line: "212, 222, 238",
    red: "#f23645", green: "#089981", optic: "#38bdf8", purple: "#c084fc", tooltipBody: "#cbd5e1",
  },
  amber: {
    subtle: "#211d18", ink1: "#f5f1e8", ink2: "#a69b8d", line: "236, 218, 190",
    red: "#f2484b", green: "#14b88a", optic: "#38bdf8", purple: "#c084fc", tooltipBody: "#a69b8d",
  },
  abyss: {
    subtle: "#152238", ink1: "#edf4ff", ink2: "#91a7c7", line: "186, 214, 255",
    red: "#f23645", green: "#0fb89b", optic: "#60a5fa", purple: "#c084fc", tooltipBody: "#91a7c7",
  },
  slate: {
    subtle: "#22252c", ink1: "#f3f4f6", ink2: "#9ca3af", line: "226, 232, 240",
    red: "#f84958", green: "#10b981", optic: "#60a5fa", purple: "#c084fc", tooltipBody: "#9ca3af",
  },
  daylight: {
    subtle: "#f1f5f9", ink1: "#0f172a", ink2: "#526071", line: "15, 23, 42",
    red: "#e11d48", green: "#047857", optic: "#2563eb", purple: "#7c3aed", tooltipBody: "#334155",
  },
  paper: {
    subtle: "#eae3d5", ink1: "#1c1917", ink2: "#5c5449", line: "44, 36, 24",
    red: "#cf223c", green: "#047857", optic: "#0f4c81", purple: "#6d28d9", tooltipBody: "#5c5449",
  },
  celadon: {
    subtle: "#dfeae4", ink1: "#10221e", ink2: "#465e58", line: "16, 42, 36",
    red: "#d1203d", green: "#047857", optic: "#0369a1", purple: "#6d28d9", tooltipBody: "#465e58",
  },
} as const satisfies Record<OpticTheme, Record<string, string>>;

function channels(hex: string) {
  return hex.slice(1).match(/../g)!.map((part) => parseInt(part, 16)).join(", ");
}

function rgbTripletToComma(raw: string, fallback: string): string {
  const parts = raw.trim().split(/[\s,]+/).filter(Boolean);
  if (parts.length === 3 && parts.every((p) => /^\d{1,3}$/.test(p) && Number(p) <= 255)) {
    return `${parts[0]}, ${parts[1]}, ${parts[2]}`;
  }
  return fallback;
}

// Lightweight Charts 4.x accepts legacy rgba() but cannot parse CSS Color 4
// syntax. Composite surfaces once so axis labels also hide the plot beneath.
export function normalizeCanvasColor(raw: string, fallback: string, background?: string): string {
  const value = raw.trim().toLowerCase();
  if (/^#[\da-f]{6}$/.test(value)) return value;
  let rgb: number[];
  let alpha = 1;
  if (/^#(?:[\da-f]{3,4}|[\da-f]{8})$/.test(value)) {
    const hex = value.length <= 5 ? value.slice(1).replace(/./g, "$&$&") : value.slice(1);
    rgb = hex.match(/../g)!.map((pair) => parseInt(pair, 16));
    if (rgb.length === 4) alpha = rgb.pop()! / 255;
  } else {
    const body = /^rgba?\(\s*(.*?)\s*\)$/.exec(value)?.[1];
    if (!body) return fallback;
    const legacy = body.includes(",");
    const parts = body.split(legacy ? /\s*,\s*/ : /\s*\/\s*/);
    const opacity = parts.length === (legacy ? 4 : 2) ? parts.pop() : undefined;
    if (!legacy && parts.length !== 1) return fallback;
    const channels = legacy ? parts : parts[0].split(/\s+/);
    if (channels.length !== 3 || !channels.every((c) => /^\d{1,3}$/.test(c) && Number(c) <= 255)) return fallback;
    rgb = channels.map(Number);
    if (opacity !== undefined) {
      if (!/^(?:\d+|\d*\.\d+)%?$/.test(opacity)) return fallback;
      alpha = parseFloat(opacity) / (opacity.endsWith("%") ? 100 : 1);
      if (alpha > 1) return fallback;
    }
  }
  if (alpha < 1) {
    if (!background) return `rgba(${rgb.join(", ")}, ${alpha})`;
    const base = background.slice(1).match(/../g)!.map((pair) => parseInt(pair, 16));
    rgb = rgb.map((channel, i) => Math.round(channel * alpha + base[i] * (1 - alpha)));
  }
  return "#" + rgb.map((v) => v.toString(16).padStart(2, "0")).join("");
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
  opticTheme = normalizeOpticTheme(opticTheme);
  const isLight = isLightTheme(opticTheme);
  const { swatch } = THEME_META[opticTheme];
  const fallback = SURFACES[opticTheme];
  const greenUp = colorScheme === "green-up";
  const redLight = isLight ? "#fb7185" : "#ff6b78";
  const greenLight = isLight ? "#34d399" : "#2dd4bf";
  const redDeep = isLight ? "#9f1239" : "#a81322";

  let styles: CSSStyleDeclaration | null = null;
  if (typeof document !== "undefined" && typeof window !== "undefined") {
    const root = document.documentElement;
    const domOptic = root.getAttribute("data-optic") || "midnight";
    const domScheme = root.getAttribute("data-color-scheme") || "red-up";
    if (domOptic === opticTheme && domScheme === colorScheme) {
      styles = window.getComputedStyle(root);
    }
  }

  const color = (name: string, value: string, background?: string) =>
    normalizeCanvasColor(readCssVar(styles, "--" + name, value), value, background);
  const bgApp = color("bg-app", swatch.app, swatch.app);
  const rgb = (name: string, value: string) => {
    const triplet = channels(value);
    return rgbTripletToComma(readCssVar(styles, "--" + name + "-rgb", triplet), triplet);
  };
  const upBase = greenUp ? fallback.green : fallback.red;
  const downBase = greenUp ? fallback.red : fallback.green;
  const upRgb = rgb("up", upBase);
  const downRgb = rgb("down", downBase);
  const goldRgb = rgb("gold", swatch.gold);
  const opticRgb = rgb("optic", fallback.optic);
  const purpleRgb = rgb("purple", fallback.purple);
  const panelRgb = rgb("bg-panel", swatch.panel);
  const ink1 = color("ink-1", fallback.ink1);
  const ink2 = color("ink-2", fallback.ink2);
  const line = (alpha: number) => `rgba(${fallback.line}, ${alpha})`;

  return {
    isLight,
    opticTheme,
    colorScheme,
    up: color("up", upBase),
    down: color("down", downBase),
    upRgb,
    downRgb,
    upLight: greenUp ? greenLight : redLight,
    upDeep: greenUp ? "#065f46" : redDeep,
    downLight: greenUp ? redLight : greenLight,
    downDeep: greenUp ? redDeep : "#065f46",
    gold: color("gold", swatch.gold),
    goldLight: isLight ? "#fbbf24" : "#fde68a",
    goldDeep: isLight ? "#92400e" : "#b45309",
    optic: color("optic", fallback.optic),
    opticLight: isLight ? "#60a5fa" : "#93e2ff",
    opticDeep: isLight ? "#1d4ed8" : "#0369a1",
    purple: color("purple", fallback.purple),
    bgApp,
    chartBg: color("chart-bg", swatch.panel, bgApp),
    panelBg: color("bg-panel", swatch.panel, bgApp),
    subtleBg: color("bg-subtle", fallback.subtle, bgApp),
    ink1,
    ink2,
    grid: line(isLight ? 0.065 : 0.075),
    zeroLine: line(isLight ? 0.22 : 0.28),
    axisText: ink2,
    crosshair: line(isLight ? 0.34 : 0.38),
    frameStroke: line(isLight ? 0.1 : 0.14),
    pillBg: `rgba(${panelRgb}, ${isLight ? 0.92 : 0.9})`,
    pillStroke: line(isLight ? 0.12 : 0.22),
    tooltipBg: `rgba(${panelRgb}, ${isLight ? 0.96 : 0.95})`,
    tooltipBorder: line(isLight ? 0.16 : 0.18),
    tooltipText: ink1,
    tooltipBody: fallback.tooltipBody,
    upRgba: (alpha: number) => `rgba(${upRgb}, ${alpha})`,
    downRgba: (alpha: number) => `rgba(${downRgb}, ${alpha})`,
    goldRgba: (alpha: number) => `rgba(${goldRgb}, ${alpha})`,
    opticRgba: (alpha: number) => `rgba(${opticRgb}, ${alpha})`,
    purpleRgba: (alpha: number) => `rgba(${purpleRgb}, ${alpha})`,
  };
}

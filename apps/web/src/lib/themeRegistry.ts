import type { DarkOpticTheme, LightOpticTheme, OpticTheme } from "@/types/core";

export interface ThemePreview {
  radius: number;
  hasSerif?: boolean;
  hasMonoTitle?: boolean;
  topRule?: boolean;
  elevated?: boolean;
}

type ThemeMeta<T extends OpticTheme> = {
  id: T;
  name: string;
  shortDesc: string;
  craftTag: string;
  preview: ThemePreview;
  tone: T extends LightOpticTheme ? "light" : "dark";
  swatch: { app: string; panel: string; control: string; gold: string };
};

export const THEME_META = {
  midnight: {
    id: "midnight", name: "午夜暗房", shortDesc: "阳极铝精密仪", craftTag: "阳极铝", tone: "dark",
    swatch: { app: "#08090c", panel: "#12161d", control: "#38bdf8", gold: "#f59e0b" },
    preview: { radius: 3 },
  },
  oled: {
    id: "oled", name: "纯黑战情", shortDesc: "纯黑直角终端", craftTag: "纯黑直角", tone: "dark",
    swatch: { app: "#000000", panel: "#07080a", control: "#38bdf8", gold: "#f59e0b" },
    preview: { radius: 0, hasMonoTitle: true },
  },
  amber: {
    id: "amber", name: "暗金殿堂", shortDesc: "奢表暗金雕琢", craftTag: "奢表暗金", tone: "dark",
    swatch: { app: "#0c0a08", panel: "#15120e", control: "#f59e0b", gold: "#f59e0b" },
    preview: { radius: 3, hasSerif: true, topRule: true, elevated: true },
  },
  console: {
    id: "console", name: "工业控台", shortDesc: "碳灰金属仪表", craftTag: "碳灰仪器", tone: "dark",
    swatch: { app: "#0e1012", panel: "#16181c", control: "#38c6f4", gold: "#fb923c" },
    preview: { radius: 2, hasMonoTitle: true, topRule: true, elevated: true },
  },
  daylight: {
    id: "daylight", name: "冰川悬浮", shortDesc: "陶瓷景深悬浮", craftTag: "陶瓷悬浮", tone: "light",
    swatch: { app: "#eaf0f7", panel: "#ffffff", control: "#2563eb", gold: "#b45309" },
    preview: { radius: 6, elevated: true },
  },
  paper: {
    id: "paper", name: "暖宣报刊", shortDesc: "金融报刊排印", craftTag: "暖宣排印", tone: "light",
    swatch: { app: "#f2ebe0", panel: "#faf6ee", control: "#0f4c81", gold: "#9a5204" },
    preview: { radius: 1, hasSerif: true, topRule: true },
  },
  celadon: {
    id: "celadon", name: "影青玉瓷", shortDesc: "东方温润护眼", craftTag: "温润青瓷", tone: "light",
    swatch: { app: "#e7f0eb", panel: "#f6faf8", control: "#0369a1", gold: "#9a5204" },
    preview: { radius: 5, elevated: true },
  },
} as const satisfies { [T in OpticTheme]: ThemeMeta<T> };

export function isOpticTheme(value: unknown): value is OpticTheme {
  return typeof value === "string" && Object.prototype.hasOwnProperty.call(THEME_META, value);
}

/** Preserve the difference between a saved midnight choice and a damaged snapshot. */
export function parseOpticTheme(value: unknown): OpticTheme | undefined {
  if (value === "abyss") return "midnight";
  if (value === "slate") return "oled";
  return isOpticTheme(value) ? value : undefined;
}

export function normalizeOpticTheme(value: unknown): OpticTheme {
  return parseOpticTheme(value) ?? "midnight";
}

export function getThemeTone(theme: OpticTheme) {
  return THEME_META[theme].tone;
}

export function isLightTheme(theme: unknown): theme is LightOpticTheme {
  return isOpticTheme(theme) && getThemeTone(theme) === "light";
}

export function isDarkTheme(theme: unknown): theme is DarkOpticTheme {
  return isOpticTheme(theme) && getThemeTone(theme) === "dark";
}

export function getThemeLabel(theme: OpticTheme) {
  return THEME_META[theme].name;
}

export const OPTIC_THEMES = Object.values(THEME_META).map(({ id }) => id);
export const DARK_THEMES = OPTIC_THEMES.filter(isDarkTheme);
export const LIGHT_THEMES = OPTIC_THEMES.filter(isLightTheme);

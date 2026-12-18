import type { DarkOpticTheme, LightOpticTheme, OpticTheme } from "@/types/core";

type ThemeMeta<T extends OpticTheme> = {
  id: T;
  name: string;
  shortDesc: string;
  tone: T extends LightOpticTheme ? "light" : "dark";
  swatch: { app: string; panel: string; control: string; gold: string };
};

export const THEME_META = {
  midnight: {
    id: "midnight", name: "午夜暗房", shortDesc: "经典黑曜石冷科技", tone: "dark",
    swatch: { app: "#08090c", panel: "#12161d", control: "#38bdf8", gold: "#f59e0b" },
  },
  oled: {
    id: "oled", name: "纯黑夜盘", shortDesc: "极致纯黑低耗省电", tone: "dark",
    swatch: { app: "#000000", panel: "#08090c", control: "#38bdf8", gold: "#f59e0b" },
  },
  amber: {
    id: "amber", name: "暗金终端", shortDesc: "暖炭黑曜石流金", tone: "dark",
    swatch: { app: "#0c0a08", panel: "#161310", control: "#f59e0b", gold: "#f59e0b" },
  },
  abyss: {
    id: "abyss", name: "深海静蓝", shortDesc: "深海驾驶舱蓝调", tone: "dark",
    swatch: { app: "#060c18", panel: "#0d1627", control: "#60a5fa", gold: "#f59e0b" },
  },
  slate: {
    id: "slate", name: "钛灰极客", shortDesc: "中性无偏色钛灰", tone: "dark",
    swatch: { app: "#101114", panel: "#17191e", control: "#e2e8f0", gold: "#f59e0b" },
  },
  daylight: {
    id: "daylight", name: "冰川日光", shortDesc: "通透纯白高对比", tone: "light",
    swatch: { app: "#f7f9fc", panel: "#ffffff", control: "#2563eb", gold: "#b45309" },
  },
  paper: {
    id: "paper", name: "金融暖纸", shortDesc: "温润米宣普鲁士蓝", tone: "light",
    swatch: { app: "#f3eee4", panel: "#fbf9f4", control: "#0f4c81", gold: "#9a5204" },
  },
  celadon: {
    id: "celadon", name: "青瓷护眼", shortDesc: "低眩光清透青雾", tone: "light",
    swatch: { app: "#ebf2ee", panel: "#f7fbf9", control: "#0369a1", gold: "#9a5204" },
  },
} as const satisfies { [T in OpticTheme]: ThemeMeta<T> };

export function isOpticTheme(value: unknown): value is OpticTheme {
  return typeof value === "string" && Object.prototype.hasOwnProperty.call(THEME_META, value);
}

export function normalizeOpticTheme(value: unknown): OpticTheme {
  return isOpticTheme(value) ? value : "midnight";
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

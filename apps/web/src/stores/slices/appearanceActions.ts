import { syncAppearance } from "@/lib/syncAppearance";
import { isLightTheme, normalizeOpticTheme } from "@/lib/themeRegistry";
import type { StateCreator } from "zustand";
import type { ColorScheme, EmotionStageKey, OpticTheme, RollingDayPulse } from "@/types/terminal";
import type { TerminalStore } from "../useTerminalStore";
import { deriveMoodFromDay } from "./helpers";

export interface AppearanceActions {
  setColorScheme: (scheme: ColorScheme) => void;
  toggleColorScheme: () => void;
  setOpticTheme: (theme: OpticTheme) => void;
  toggleOpticTheme: () => void;
  setMarketMoodStage: (stage: EmotionStageKey) => void;
  setRollingDays: (days: RollingDayPulse[]) => void;
  setDayIdx: (idx: number) => void;
}

export const createAppearanceActions: StateCreator<TerminalStore, [], [], AppearanceActions> = (set, get) => ({
  setColorScheme: (scheme) => {
    syncAppearance(get().opticTheme, "precision", scheme);
    set({ colorScheme: scheme });
  },

  toggleColorScheme: () => {
    const next: ColorScheme = get().colorScheme === "red-up" ? "green-up" : "red-up";
    syncAppearance(get().opticTheme, "precision", next);
    set({ colorScheme: next });
  },

  setOpticTheme: (theme) => {
    const opticTheme = normalizeOpticTheme(theme);
    const remembered = isLightTheme(opticTheme) ? { lastLightTheme: opticTheme } : { lastDarkTheme: opticTheme };
    syncAppearance(opticTheme, "precision", get().colorScheme);
    set({ opticTheme, ...remembered, followSystem: false });
  },

  toggleOpticTheme: () => {
    const { opticTheme, lastDarkTheme, lastLightTheme, setOpticTheme } = get();
    setOpticTheme(isLightTheme(opticTheme) ? lastDarkTheme : lastLightTheme);
  },

  setMarketMoodStage: (stage) => {
    if (typeof document !== "undefined") {
      document.documentElement.setAttribute("data-mood", stage);
    }
    set({ marketMoodStage: stage });
  },

  setRollingDays: (days) =>
    set((st) => {
      const clampedIdx = days.length > 0 ? Math.min(st.dayIdx, days.length - 1) : 0;
      const mood = deriveMoodFromDay(days[clampedIdx]);
      if (typeof document !== "undefined") {
        document.documentElement.setAttribute("data-mood", mood);
      }
      return {
        rollingDays: days,
        dayIdx: clampedIdx,
        marketMoodStage: mood,
      };
    }),

  setDayIdx: (idx) => {
    const days = get().rollingDays;
    const maxIdx = Math.max(0, days.length - 1);
    const clamped = Math.max(0, Math.min(maxIdx, idx));
    const mood = deriveMoodFromDay(days[clamped]);
    if (typeof document !== "undefined") {
      document.documentElement.setAttribute("data-mood", mood);
    }
    set({ dayIdx: clamped, marketMoodStage: mood });
  },
});

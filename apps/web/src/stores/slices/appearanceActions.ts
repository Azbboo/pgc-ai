import type { StateCreator } from "zustand";
import type { ColorScheme, EmotionStageKey, OpticTheme, RollingDayPulse, VisualStyle } from "@/types/terminal";
import type { TerminalStore } from "../useTerminalStore";
import { deriveMoodFromDay } from "./helpers";

export interface AppearanceActions {
  setColorScheme: (scheme: ColorScheme) => void;
  toggleColorScheme: () => void;
  setOpticTheme: (theme: OpticTheme) => void;
  toggleOpticTheme: () => void;
  toggleVisualStyle: () => void;
  setVisualStyle: (style: VisualStyle) => void;
  setMarketMoodStage: (stage: EmotionStageKey) => void;
  setRollingDays: (days: RollingDayPulse[]) => void;
  setDayIdx: (idx: number) => void;
}

export const createAppearanceActions: StateCreator<TerminalStore, [], [], AppearanceActions> = (set, get) => ({
  setColorScheme: (scheme) => {
    if (typeof document !== "undefined") {
      document.documentElement.setAttribute("data-color-scheme", scheme);
    }
    set({ colorScheme: scheme });
  },

  toggleColorScheme: () => {
    const next: ColorScheme = get().colorScheme === "red-up" ? "green-up" : "red-up";
    if (typeof document !== "undefined") {
      document.documentElement.setAttribute("data-color-scheme", next);
    }
    set({ colorScheme: next });
  },

  setOpticTheme: (theme) => {
    if (typeof document !== "undefined") {
      document.documentElement.setAttribute("data-optic", theme);
    }
    set({ opticTheme: theme, followSystem: false });
  },

  toggleOpticTheme: () => {
    const next: OpticTheme = get().opticTheme !== "daylight" ? "daylight" : "midnight";
    if (typeof document !== "undefined") {
      document.documentElement.setAttribute("data-optic", next);
    }
    set({ opticTheme: next, followSystem: false });
  },

  toggleVisualStyle: () => {
    const next: VisualStyle = get().visualStyle === "precision" ? "frosted" : "precision";
    if (typeof document !== "undefined") {
      document.documentElement.setAttribute("data-style", next);
    }
    set({ visualStyle: next });
  },

  setVisualStyle: (style) => {
    if (typeof document !== "undefined") {
      document.documentElement.setAttribute("data-style", style);
    }
    set({ visualStyle: style });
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

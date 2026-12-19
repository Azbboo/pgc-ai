"use client";

import { useLayoutEffect } from "react";
import { syncAppearance } from "@/lib/syncAppearance";
import { useTerminalStore } from "@/stores/useTerminalStore";

export function useAppearanceSync() {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const followSystem = useTerminalStore((s) => s.followSystem);

  useLayoutEffect(() => {
    syncAppearance(opticTheme, "precision", colorScheme);
  }, [opticTheme, colorScheme]);

  useLayoutEffect(() => {
    if (!followSystem) return;
    const pref = window.matchMedia("(prefers-color-scheme: dark)");
    const apply = () => {
      const state = useTerminalStore.getState();
      if (!state.followSystem) return;
      const theme = pref.matches ? state.lastDarkTheme : state.lastLightTheme;
      if (state.opticTheme !== theme) {
        syncAppearance(theme, "precision", state.colorScheme);
        useTerminalStore.setState({ opticTheme: theme });
      }
    };
    apply();
    pref.addEventListener("change", apply);
    return () => pref.removeEventListener("change", apply);
  }, [followSystem]);

  return opticTheme;
}

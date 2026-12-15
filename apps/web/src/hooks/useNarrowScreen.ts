"use client";

import { useSyncExternalStore } from "react";

function mediaQuery(query: string) {
  const subscribe = (change: () => void) => {
    const media = window.matchMedia(query);
    media.addEventListener("change", change);
    return () => media.removeEventListener("change", change);
  };
  return function useMatches() {
    return useSyncExternalStore(
      subscribe,
      () => window.matchMedia(query).matches,
      () => false
    );
  };
}

export const useNarrowScreen = mediaQuery("(max-width: 639px)");
export const useMobileWorkspace = mediaQuery("(max-width: 767px)");
export const useSmallWorkspace = mediaQuery("(max-width: 1023px)");

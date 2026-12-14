"use client";

import { useQuoteClock as useSharedClock } from "@/hooks/useQuoteClock";

/** Use the same visibility-aware heartbeat for every quote in both markets. */
export function useQuoteClock() {
  return useSharedClock().getTime();
}

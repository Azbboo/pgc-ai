"use client";

import { useQuoteClock } from "@/hooks/useQuoteClock";
import { usLedgerDate } from "./usReview";

export function useUsDay() {
  return usLedgerDate(useQuoteClock().toISOString());
}

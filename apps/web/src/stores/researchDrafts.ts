import type { ResearchEvent } from "@/lib/researchNotesApi";
import { create } from "zustand";
import { useAuthStore } from "./useAuthStore";

export type Draft = {
  sources?: ResearchEvent[];
  opposing?: string;
  title: string;
  thesis: string;
  counter: string;
  evidence: string;
  deadline: string;
};
const empty: Draft = { title: "", thesis: "", counter: "", evidence: "", deadline: "" };

// Unsaved personal text stays in memory only, keyed by instrument and discarded on identity change.
export const useResearchDrafts = create<{
  bySymbol: Record<string, Draft>;
  update: (symbol: string, patch: Partial<Draft>) => void;
  remove: (symbol: string) => void;
}>((set) => ({
  bySymbol: {},
  update: (symbol, patch) =>
    set((s) => ({
      bySymbol: { ...s.bySymbol, [symbol]: { ...(s.bySymbol[symbol] ?? empty), ...patch } },
    })),
  remove: (symbol) =>
    set((s) => {
      const bySymbol = { ...s.bySymbol };
      delete bySymbol[symbol];
      return { bySymbol };
    }),
}));

useAuthStore.subscribe((s, prev) => {
  if (s.authUser?.user_id !== prev.authUser?.user_id) useResearchDrafts.setState({ bySymbol: {} });
});

export function useResearchDraft(symbol: string) {
  return useResearchDrafts((s) => s.bySymbol[symbol] ?? empty);
}

export function shanghaiDay(timestamp: string) {
  const t = Date.parse(timestamp);
  if (!Number.isFinite(t)) return "—";
  return new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(t);
}

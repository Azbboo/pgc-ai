import type { SectorLevelKey } from "@/lib/sectorResonanceApi";
import type { TerminalStore } from "./useTerminalStore";

/** Trading screen only. No private positions, draft or identity in a market context. */
export type MainlineFocus = {
  level: SectorLevelKey;
  code: string;
  name: string;
  symbol: string;
  stock: string;
  day: string;
  memberDay: string | null;
  members: number;
  covered: number;
  avg: number;
  red: number;
  phase: string;
};

export function activeMainline(s: Pick<TerminalStore, "mainline" | "activeSymbol" | "leftTab" | "watchPanel" | "hideSymbols">) {
  const f = s.mainline;
  return !s.hideSymbols && s.leftTab === "mainline" && s.watchPanel === "chart" &&
    f?.symbol === s.activeSymbol ? f : null;
}


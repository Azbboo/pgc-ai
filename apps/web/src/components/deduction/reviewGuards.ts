import { useTerminalStore } from "@/stores/useTerminalStore";
import type { HotmoneyReviewPayload } from "@/types/review";

export function reviewHidden(state = useTerminalStore.getState()) {
  return state.privacyMode || state.hideSymbols || state.hideResearch;
}

/** Old responses may contain only the visible warnings. Always union all available evidence. */
export function blockedSymbols(data?: HotmoneyReviewPayload | null) {
  const pool = data?.focus_watchlist;
  const warnings = data?.noodle_warnings;
  const blocked = new Set((pool?.blocked_symbols ?? []).map((s) => s.toUpperCase()));
  for (const row of [
    ...(pool?.avoid_zone ?? []),
    ...(data?.capital_camps?.capital_traps ?? []),
    ...(warnings?.limit_downs_and_nukes ?? []),
    ...(warnings?.deep_retrace_traps ?? []),
    ...(warnings?.broken_boards ?? []).filter((r) => r.risk_tag === "炸板大面"),
    ...(data?.broken_board_watch ?? []).filter((r) => r.risk_flag),
  ]) {
    if (row.symbol) blocked.add(row.symbol.toUpperCase());
  }
  return blocked;
}

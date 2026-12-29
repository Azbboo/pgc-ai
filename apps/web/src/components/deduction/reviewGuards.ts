import { useTerminalStore } from "@/stores/useTerminalStore";
import type { HotmoneyReviewPayload } from "@/types/review";

const SOFT_RISK_TAGS = new Set(["高标断板核", "断板大阴警示"]);

export function reviewHidden(state = useTerminalStore.getState()) {
  return state.privacyMode || state.hideSymbols || state.hideResearch;
}

function isRiskV2(data?: HotmoneyReviewPayload | null): boolean {
  const pool = data?.focus_watchlist;
  return typeof pool?.risk_version === "number" && pool.risk_version >= 2 && Array.isArray(pool.hard_blocked_symbols);
}

/** Strict hard-blocked symbols. Falls back conservatively to blocked_symbols on legacy snapshots (< v2). */
export function hardBlockedSymbols(data?: HotmoneyReviewPayload | null): Set<string> {
  const pool = data?.focus_watchlist;
  const warnings = data?.noodle_warnings;
  const v2 = isRiskV2(data);
  const seed = v2 ? (pool?.hard_blocked_symbols ?? []) : (pool?.blocked_symbols ?? []);
  const blocked = new Set(seed.map((s) => s.toUpperCase()));
  for (const row of [
    ...(pool?.avoid_zone ?? []),
    ...(data?.capital_camps?.capital_traps ?? []),
    ...(warnings?.limit_downs_and_nukes ?? []).filter((r) => !v2 || !SOFT_RISK_TAGS.has(r.risk_tag)),
    ...(warnings?.deep_retrace_traps ?? []),
    ...(warnings?.broken_boards ?? []).filter((r) => r.risk_tag === "炸板大面"),
    ...(data?.broken_board_watch ?? []).filter((r) => r.risk_flag && (!v2 || !SOFT_RISK_TAGS.has(r.risk_flag))),
  ]) {
    if (row.symbol) blocked.add(row.symbol.toUpperCase());
  }
  return blocked;
}

/** Soft-warning symbols (risk_version >= 2 only, excluding any hard-blocked symbol). */
export function softWarningSymbols(data?: HotmoneyReviewPayload | null): Set<string> {
  if (!isRiskV2(data)) return new Set();
  const pool = data?.focus_watchlist;
  const warnings = data?.noodle_warnings;
  const hard = hardBlockedSymbols(data);
  const soft = new Set((pool?.soft_warning_symbols ?? []).map((s) => s.toUpperCase()));
  for (const row of [
    ...(warnings?.limit_downs_and_nukes ?? []).filter((r) => SOFT_RISK_TAGS.has(r.risk_tag)),
    ...(data?.broken_board_watch ?? []).filter((r) => r.risk_flag && SOFT_RISK_TAGS.has(r.risk_flag)),
  ]) {
    if (row.symbol) soft.add(row.symbol.toUpperCase());
  }
  for (const sym of hard) soft.delete(sym);
  return soft;
}

/** Old responses may contain only the visible warnings. Always union all available hard-risk evidence. */
export function blockedSymbols(data?: HotmoneyReviewPayload | null): Set<string> {
  return hardBlockedSymbols(data);
}

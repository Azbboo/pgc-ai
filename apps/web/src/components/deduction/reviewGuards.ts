import { useTerminalStore } from "@/stores/useTerminalStore";
import type { HotmoneyReviewPayload } from "@/types/review";

const SOFT_RISK_TAGS = new Set(["高标断板核", "断板大阴警示"]);
const UNAVAILABLE_JUDGE_STATUSES = new Set(["NOT_PUBLISHED", "UNAVAILABLE", "UNARCHIVED"]);

export interface RiskGuardState {
  ready: boolean;
  reason: string;
  hardBlocked: Set<string>;
  softWarnings: Set<string>;
}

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

/** Separate verified risk readiness from unknown / unpublished / loading / day-mismatch states. */
export function evaluateReviewRisk(
  data?: HotmoneyReviewPayload | null,
  opts?: { selectedDay?: string; loading?: boolean; changing?: boolean; error?: boolean }
): RiskGuardState {
  const empty = (): RiskGuardState => ({
    ready: false,
    reason: "",
    hardBlocked: new Set(),
    softWarnings: new Set(),
  });

  if (opts?.changing || (opts?.selectedDay && data && data.trade_date !== opts.selectedDay)) {
    return { ...empty(), reason: "交易日切换同步中，暂不可加入计划或推演" };
  }
  if (!data) {
    return {
      ...empty(),
      reason: opts?.loading
        ? "正在核验当日风险清单，请稍后再试"
        : opts?.error
          ? "当日风险清单读取失败，已暂停加入计划与推演"
          : "当日风险清单尚未就绪，已暂停加入计划与推演",
    };
  }

  const pool = data.focus_watchlist;
  const judgeStatus = pool?.ai_judge?.status;
  const riskUnavailable =
    pool?.risk_status === "UNAVAILABLE" ||
    (pool?.risk_status !== "READY" && Boolean(judgeStatus && UNAVAILABLE_JUDGE_STATUSES.has(judgeStatus)));

  if (riskUnavailable) {
    const reason =
      judgeStatus === "NOT_PUBLISHED"
        ? "当日收盘归档尚未发布，风险清单暂不可核验，已暂停写入"
        : judgeStatus === "UNARCHIVED"
          ? "该历史交易日未归档，风险清单暂不可核验，已暂停写入"
          : "收盘风险归档暂不可用，已暂停加入计划与推演";
    return { ...empty(), reason };
  }

  return {
    ready: true,
    reason: "",
    hardBlocked: hardBlockedSymbols(data),
    softWarnings: softWarningSymbols(data),
  };
}

export function canWriteReviewSymbol(risk: RiskGuardState, symbol: string): boolean {
  return risk.ready && !risk.hardBlocked.has(symbol.toUpperCase());
}

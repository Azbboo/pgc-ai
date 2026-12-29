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

/** Separate verified risk readiness from unknown / unpublished / loading / error / day-mismatch states (Fail-Closed). */
export function evaluateReviewRisk(
  data?: HotmoneyReviewPayload | null,
  opts?: { selectedDay?: string; loading?: boolean; changing?: boolean; error?: boolean }
): RiskGuardState {
  const sameDay = Boolean(data && (!opts?.selectedDay || data.trade_date === opts.selectedDay));
  const conservativeHard = sameDay ? hardBlockedSymbols(data) : new Set<string>();
  const conservativeSoft = sameDay ? softWarningSymbols(data) : new Set<string>();
  const deny = (reason: string): RiskGuardState => ({
    ready: false,
    reason,
    hardBlocked: conservativeHard,
    softWarnings: conservativeSoft,
  });

  if (opts?.changing || (opts?.selectedDay && data && data.trade_date !== opts.selectedDay)) {
    return {
      ready: false,
      reason: "交易日切换同步中，暂不可加入计划或推演",
      hardBlocked: new Set(),
      softWarnings: new Set(),
    };
  }
  if (opts?.error) {
    return deny("当日风险清单读取失败，已暂停加入计划与推演");
  }
  if (opts?.loading) {
    return deny("正在核验当日风险清单，请稍后再试");
  }
  if (!data) {
    return deny("当日风险清单尚未就绪，已暂停加入计划与推演");
  }

  const pool = data.focus_watchlist;
  if (!pool) {
    return deny("当日风险清单缺失，已暂停加入计划与推演");
  }

  const judgeStatus = pool.ai_judge?.status;
  if (judgeStatus && UNAVAILABLE_JUDGE_STATUSES.has(judgeStatus)) {
    const reason =
      judgeStatus === "NOT_PUBLISHED"
        ? "当日收盘归档尚未发布，风险清单暂不可核验，已暂停写入"
        : judgeStatus === "UNARCHIVED"
          ? "该历史交易日未归档，风险清单暂不可核验，已暂停写入"
          : "收盘风险归档暂不可用，已暂停加入计划与推演";
    return deny(reason);
  }

  if (pool.risk_status !== "READY") {
    const reason =
      pool.risk_status === "UNAVAILABLE"
        ? "收盘风险归档暂不可用，已暂停加入计划与推演"
        : "当日风险状态未核验，已暂停加入计划与推演";
    return deny(reason);
  }

  const hasVerifiableLists =
    Array.isArray(pool.hard_blocked_symbols) && Array.isArray(pool.soft_warning_symbols);
  if (!hasVerifiableLists) {
    return deny("当日风险清单结构不完整，已暂停加入计划与推演");
  }

  return {
    ready: true,
    reason: "",
    hardBlocked: conservativeHard,
    softWarnings: conservativeSoft,
  };
}

export function canWriteReviewSymbol(risk: RiskGuardState, symbol: string): boolean {
  return risk.ready && !risk.hardBlocked.has(symbol.toUpperCase());
}

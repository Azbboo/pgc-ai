import { auctionDisplayText } from "@/lib/displayText";
import { fmtPct } from "@/lib/formatters";
import type {
  AuctionCandidateItem,
  AuctionDisplayState,
  AuctionMatrixPayload,
  AuctionOutcomesSummary,
  AuctionScorerVersion,
  AuctionSectorBoardItem,
  AuctionSectorGrade,
} from "@/types/callAuction";
import {
  V6_STRATEGY_PILLS,
  auctionStrategyLabels,
  resolveAuctionQuantScore,
  resolveAuctionRowRole,
} from "./auctionPresentation";

export type AuctionSortKey =
  | "after_auc_pct"
  | "cur_pct_chg"
  | "auc_pct_chg"
  | "score"
  | "auc_amt_yi"
  | "auc_to_pre_vol_pct";

export type AuctionSectorSortKey = "strength" | "avg_chg" | "auc_net" | "after_auc_premium";

export const SECTOR_SORT_OPTIONS: Array<{ key: AuctionSectorSortKey; label: string }> = [
  { key: "strength", label: "强度" },
  { key: "avg_chg", label: "涨幅" },
  { key: "auc_net", label: "净额" },
  { key: "after_auc_premium", label: "涨幅差" },
];

export const STRATEGY_PILLS = V6_STRATEGY_PILLS;

export type TailBadgeMeta = {
  label: string;
  tone: "dump" | "fade" | "surge" | "ambush" | "missing";
  chipCls: string;
  dotCls: string;
  title: string;
};

const tailBadges = {
  SEVERE_DUMP: {
    label: "尾段砸盘警示", tone: "dump", chipCls: "border-gold/55 bg-gold/15 text-gold font-medium", dotCls: "bg-gold",
  },
  MILD_FADE: { label: "尾段回落", tone: "fade", chipCls: "border-gold/40 bg-gold/10 text-gold", dotCls: "bg-gold" },
  TAIL_SURGE: { label: "尾段抢筹", tone: "surge", chipCls: "border-up/40 bg-up/10 text-up", dotCls: "bg-up" },
  TAIL_AMBUSH: {
    label: "尾段暴拉警示", tone: "ambush", chipCls: "border-gold/55 bg-gold/15 text-gold font-medium", dotCls: "bg-gold",
  },
  DATA_MISSING: {
    label: "尾段缺测", tone: "missing", chipCls: "border-hairline bg-subtle text-ink2", dotCls: "bg-ink2",
  },
} as const;

export const TAIL_BLOCK_NOTE = "已拦截核心抢筹与S级";

export { auctionDisplayText, auctionStrategyLabels };

export function displayStockName(item: { name?: string | null; code?: string | null; symbol: string }): string {
  return item.name?.trim() || item.code?.trim() || item.symbol;
}

export type AuctionTail = Pick<AuctionCandidateItem, "tail_pattern" | "tail_summary" | "tail_60s_chg" |
  "drop_from_0920_peak" | "late_smash_zt" | "tail_hard_block">;

function tailChanges(item: AuctionTail) {
  const { tail_60s_chg: last, drop_from_0920_peak: drop } = item;
  return {
    last60: Number.isFinite(last) ? fmtPct(last) : "",
    drop: drop != null && Number.isFinite(drop) && drop < 0 ? fmtPct(drop) : "",
  };
}

export function tailPatternBadge(item: AuctionTail): TailBadgeMeta | null {
  const pattern = item.tail_pattern;
  if (!pattern || !Object.hasOwn(tailBadges, pattern)) return null;
  const badge = tailBadges[pattern as keyof typeof tailBadges];
  if (pattern === "DATA_MISSING") {
    const summary = auctionDisplayText(item.tail_summary);
    return { ...badge, title: [summary, "暂无可比尾段逐笔轨迹"].filter(Boolean).join(" · ") };
  }
  const { last60, drop } = tailChanges(item);
  const allowBlockNote = pattern !== "TAIL_AMBUSH" && Boolean(item.tail_hard_block);
  const title = [
    auctionDisplayText(item.tail_summary),
    last60 && `尾60秒 ${last60}`,
    drop && `较09:20高点回落 ${drop}`,
    pattern !== "TAIL_AMBUSH" && item.late_smash_zt && "09:24涨停尾段砸开",
    allowBlockNote && TAIL_BLOCK_NOTE,
  ].filter(Boolean).join(" · ");
  return { ...badge, title: title || badge.label };
}

export function formatTailDetailLine(item: AuctionCandidateItem, includeStandaloneChange = false) {
  const summary = auctionDisplayText(item.tail_summary);
  const bid = item.open_bid_pct;
  const changes = tailChanges(item);
  if (!summary && !Number.isFinite(bid) && !(includeStandaloneChange && changes.last60)) return null;
  // Some unarchived rows have only a zero opening change. Avoid an empty strip.
  if (!summary && !changes.last60 && !changes.drop && bid === 0 && !item.tail_pattern && !item.tail_hard_block) return null;
  return { summary, ...changes, openBid: Number.isFinite(bid) && bid !== 0 ? fmtPct(bid) : "" };
}

export function auctionRiskReasons(item: AuctionCandidateItem): string[] {
  return (item.veto_reasons ?? []).map(auctionDisplayText).filter(
    (reason) => reason && !(item.tail_pattern === "SEVERE_DUMP" && reason.includes("尾段"))
  );
}

export function secondaryRiskReason(item: AuctionCandidateItem): string {
  return auctionRiskReasons(item)[0] || (item.chg_risk_flag ? "高开防追风险" : "");
}

export const SEAL_LABELS: Record<string, { label: string; cls: string }> = {
  new_seal: { label: "新封涨停", cls: "bg-up/15 text-up" },
  add: { label: "加单封强", cls: "bg-up/15 text-up" },
  expanded: { label: "封单递增", cls: "bg-up/15 text-up" },
  stable: { label: "封单稳固", cls: "bg-gold/15 text-gold" },
  reduce: { label: "撤单缩水", cls: "bg-purpleWarn/15 text-purpleWarn" },
  shrunk: { label: "封单缩水", cls: "bg-purpleWarn/15 text-purpleWarn" },
  gone: { label: "最后撤单", cls: "bg-down/15 text-down" },
  none: { label: "常规竞价", cls: "bg-subtle text-ink2" },
};

export function resolveSectorStrengthScore(input: {
  strength_score?: number | null;
  sector_score?: number | null;
}): number {
  if (typeof input.strength_score === "number" && Number.isFinite(input.strength_score)) {
    return Math.max(0, Math.min(100, Math.round(input.strength_score)));
  }
  const legacy =
    typeof input.sector_score === "number" && Number.isFinite(input.sector_score) ? input.sector_score : 10;
  return Math.max(20, Math.min(92, Math.round(32 + Math.max(0, legacy - 10) * 6)));
}

export function sectorGradeMeta(score: number, explicitGrade?: string | null): {
  grade: AuctionSectorGrade; label: string; badgeCls: string; barCls: string; textCls: string;
} {
  const safeScore = Number.isFinite(score) ? score : 0;
  const g: AuctionSectorGrade =
    explicitGrade === "S" || explicitGrade === "A" || explicitGrade === "B" || explicitGrade === "C"
      ? explicitGrade
      : safeScore >= 80 ? "S" : safeScore >= 65 ? "A" : safeScore >= 50 ? "B" : "C";
  if (g === "S") return { grade: "S", label: "绝对主线", badgeCls: "border-up/50 bg-up/15 text-up", barCls: "bg-up", textCls: "text-up" };
  if (g === "A") return { grade: "A", label: "强势发酵", badgeCls: "border-gold/50 bg-gold/15 text-gold", barCls: "bg-gold", textCls: "text-gold" };
  if (g === "B") return { grade: "B", label: "活跃轮动", badgeCls: "border-optic/45 bg-optic/15 text-optic", barCls: "bg-optic", textCls: "text-optic" };
  return { grade: "C", label: "偏弱观察", badgeCls: "border-hairline bg-subtle text-ink2", barCls: "bg-ink2/45", textCls: "text-ink2" };
}

export function filterAndSortSectors(
  sectors: AuctionSectorBoardItem[],
  query: string,
  sortKey: AuctionSectorSortKey
): AuctionSectorBoardItem[] {
  const q = query.trim().toLowerCase();
  const filtered = q
    ? sectors.filter((s) => s.theme_name.toLowerCase().includes(q) || s.theme_code.toLowerCase().includes(q))
    : sectors;

  const valOf = (s: AuctionSectorBoardItem): number => {
    if (sortKey === "avg_chg") return Number.isFinite(s.avg_chg) ? s.avg_chg : -999;
    if (sortKey === "auc_net") return Number.isFinite(s.auc_net) ? s.auc_net : -1e15;
    if (sortKey === "after_auc_premium") {
      return typeof s.after_auc_premium === "number" && Number.isFinite(s.after_auc_premium)
        ? s.after_auc_premium
        : -999;
    }
    return resolveSectorStrengthScore(s);
  };

  return [...filtered].sort((a, b) => {
    const diff = valOf(b) - valOf(a);
    if (diff !== 0) return diff;
    return resolveSectorStrengthScore(b) - resolveSectorStrengthScore(a);
  });
}

export function verdictBadge(
  item: AuctionCandidateItem,
  version: AuctionScorerVersion = "v6"
): { label: string; cls: string } {
  const role = resolveAuctionRowRole(item, version);
  if (role === "sector_supplement") return { label: "板块领涨", cls: "border-optic/45 bg-optic/10 text-optic" };
  if (version === "v6" && role !== "v6_main") {
    if (role === "locked_limit") return { label: "一字风向", cls: "border-gold/50 bg-gold/15 text-gold" };
    return { label: "盘口观察", cls: "border-hairline bg-subtle text-ink2" };
  }
  const t = item.verdict_tier;
  if (t === "CORE_MEAT" || t === "S_PICK") return { label: "核心抢筹", cls: "border-up/50 bg-up/15 text-up" };
  if (t === "A_PICK") return { label: "A级精选", cls: "border-gold/50 bg-gold/15 text-gold" };
  if (t === "HIGH_RISK" || t === "REJECT")
    return { label: "风控规避", cls: "border-down/45 bg-down/10 text-down" };
  return { label: "盘口观察", cls: "border-hairline bg-subtle text-ink2" };
}

export function sortAuctionCandidates(
  candidates: AuctionCandidateItem[],
  sortKey: AuctionSortKey,
  sortAsc: boolean
): AuctionCandidateItem[] {
  const valOf = (c: AuctionCandidateItem): number => {
    if (sortKey === "after_auc_pct") return c.after_auc_pct ?? -999;
    if (sortKey === "cur_pct_chg") return c.cur_pct_chg ?? -999;
    if (sortKey === "auc_pct_chg") return c.auc_pct_chg ?? -999;
    if (sortKey === "auc_amt_yi") return c.auc_amt_yi ?? 0;
    if (sortKey === "auc_to_pre_vol_pct") return c.auc_to_pre_vol_pct ?? 0;
    const baseScore = Number.isFinite(c.dual_ai_prob) ? c.dual_ai_prob : (resolveAuctionQuantScore(c) ?? 0);
    return baseScore + (c.is_sector_supplement ? -100 : 0);
  };
  return [...candidates].sort((a, b) => {
    if (sortKey === "score") {
      // Keep blocked rows last in both directions, sorting by score within each group.
      const blocked = Number(Boolean(a.tail_hard_block)) - Number(Boolean(b.tail_hard_block));
      if (blocked !== 0) return blocked;
    } else {
      const missing = (row: AuctionCandidateItem) =>
        !Number.isFinite(row[sortKey]) ||
        ((sortKey === "auc_amt_yi" || sortKey === "auc_to_pre_vol_pct") && (row[sortKey] ?? 0) <= 0);
      if (missing(a) !== missing(b)) return missing(a) ? 1 : -1;
    }
    const diff = valOf(a) - valOf(b);
    return sortAsc ? diff : -diff;
  });
}

export function mainPoolRankValue(
  item: Pick<
    AuctionCandidateItem,
    "main_pool_rank" | "is_observation" | "is_sector_supplement" | "strategy_tags" | "verdict_tier"
  >,
  version: AuctionScorerVersion = "v6"
): number | null {
  const role = resolveAuctionRowRole(item, version);
  if (version === "v6" && role !== "v6_main") return null;
  if (role === "locked_limit" || role === "sector_supplement" || role === "observation" || role === "observation_low_open") {
    return null;
  }
  const rank = item.main_pool_rank;
  return typeof rank === "number" && Number.isInteger(rank) && rank >= 1 ? rank : null;
}

export function resolveScorerVersion(
  matrix?: Pick<AuctionMatrixPayload, "scorer_version"> | null
): AuctionScorerVersion {
  return matrix?.scorer_version === "v6" ? "v6" : "v5";
}

export const V6_BIG_MEAT_TIP =
  "以竞价成交价为准，次日最高涨幅至少 5%，且收盘涨幅至少 2%，已校正除权";
export const V5_BIG_MEAT_TIP =
  "当日封住涨停，或次日最高涨幅达到 5%，或次日收涨至少 4%。仅统计已取得次日收盘的记录。";

export type ResolvedOutcomeDisplay = {
  version: AuctionScorerVersion;
  days: number;
  total: number;
  bigMeatRate: number | null;
  avgT0Close: number | null;
  avgT1Close: number | null;
  t1Label: string;
  bigMeatTip: string;
  rangeTitle: string;
  hasSamples: boolean;
};

export function resolveOutcomeDisplay(
  matrix?: Pick<AuctionMatrixPayload, "scorer_version"> | null,
  outcomes?: AuctionOutcomesSummary | null
): ResolvedOutcomeDisplay | null {
  if (!matrix || !outcomes) return null;
  const version = resolveScorerVersion(matrix);
  if (version === "v6") {
    const v6 = outcomes.v6;
    const total = v6 && Number.isFinite(v6.total) && v6.total > 0 ? v6.total : 0;
    const days = total > 0 ? (v6?.actual_days ?? v6?.days ?? outcomes.days) : 0;
    return {
      version: "v6",
      days,
      total,
      bigMeatRate: total > 0 ? (v6?.big_meat_rate ?? null) : null,
      avgT0Close: null,
      avgT1Close: total > 0 ? (v6?.avg_t1_close_from_auc ?? null) : null,
      t1Label: "次日收盘较竞价",
      bigMeatTip: V6_BIG_MEAT_TIP,
      rangeTitle: total > 0 ? `除权口径最近已结近 ${days} 日样本` : "新口径样本待沉淀，不混用历史统计",
      hasSamples: total > 0,
    };
  }
  const total = Number.isFinite(outcomes.total) && outcomes.total > 0 ? outcomes.total : 0;
  return {
    version: "v5",
    days: outcomes.actual_days ?? outcomes.days,
    total,
    bigMeatRate: total > 0 ? outcomes.big_meat_rate : null,
    avgT0Close: total > 0 ? outcomes.avg_t0_o2c : null,
    avgT1Close: total > 0 ? outcomes.avg_t1_close : null,
    t1Label: "次日收盘",
    bigMeatTip: V5_BIG_MEAT_TIP,
    rangeTitle: [outcomes.first_date, outcomes.last_date].filter(Boolean).join(" 至 "),
    hasSamples: total > 0,
  };
}

export function isObservationOnlyDay(matrix?: AuctionMatrixPayload | null): boolean {
  if (!matrix) return false;
  if (matrix.is_observation_only_day === true) return true;
  if (matrix.is_observation_only_day === false) return false;
  return matrix.display_state === "observation_only";
}

export function isWarningsOnlyDay(matrix?: AuctionMatrixPayload | null): boolean {
  if (!matrix) return false;
  if (matrix.display_state === "warnings_only") return true;
  const ds = matrix.display_state;
  if (ds === "market_closed" || ds === "pre_open" || ds === "corrupted_archive" || isObservationOnlyDay(matrix)) {
    return false;
  }
  const hasWarnings = Boolean((matrix.nuclear_warnings?.length ?? 0) > 0 || (matrix.overheat_warnings?.length ?? 0) > 0);
  return (
    hasWarnings &&
    !matrix.candidates.length &&
    !matrix.locked_limit_bellwethers.length &&
    !matrix.sector_board.length &&
    !(matrix.observation_items?.length) &&
    !(matrix.strategy_counts?.all)
  );
}

export type AuctionEmptyNotice = {
  state: AuctionDisplayState | "error";
  title: string;
  description?: string;
};

export function resolveEmptySnapshotNotice(
  matrix: AuctionMatrixPayload | null | undefined,
  hasAvailableStockDay: boolean,
  selectedSector: string | null
): AuctionEmptyNotice | null {
  if (!matrix) return { state: "error", title: "竞价读取失败" };
  if (isObservationOnlyDay(matrix)) return null;
  const ds = matrix.display_state;
  if (ds === "market_closed") {
    return { state: "market_closed", title: matrix.phase_label || "当日休市", description: "交易日历确认当日休市，可切换查看最近交易日竞价记录。" };
  }
  if (ds === "corrupted_archive") {
    return { state: "corrupted_archive", title: matrix.phase_label || "原始竞价记录不完整，暂不可用", description: "当日冻结原件校验未通过或修订暂不可用，未展示替代数据，可返回最新或查看其他交易日。" };
  }
  const hasWarnings = Boolean((matrix.nuclear_warnings?.length ?? 0) > 0 || (matrix.overheat_warnings?.length ?? 0) > 0);
  if (ds === "pre_open") {
    const hasPreview = Boolean(
      matrix.candidates.length || matrix.sector_board.length || matrix.locked_limit_bellwethers.length ||
      matrix.observation_items?.length || hasWarnings
    );
    return hasPreview ? null : { state: "pre_open", title: matrix.phase_label || "盘前准备 · 等待竞价展示", description: "暂未到竞价展示时点，可回看最近交易日记录或等待盘前试盘。" };
  }
  if (ds === "frozen" || ds === "recomputed" || ds === "warnings_only" || hasWarnings) return null;
  if (ds === "empty") {
    return { state: "empty", title: matrix.phase_label || "当日暂无竞价记录", description: "缺少当日竞价量价与观察资料，可返回最新或查看最近可用日。" };
  }
  const hasAny = Boolean(
    (matrix.strategy_counts?.all ?? 0) > 0 ||
    matrix.sector_board.length || matrix.candidates.length || matrix.locked_limit_bellwethers.length ||
    matrix.observation_items?.length
  );
  return !hasAny && !selectedSector && !hasAvailableStockDay ? { state: "empty", title: "当日暂无竞价记录" } : null;
}

export type ObservationCategory = "all" | "low_open" | "bj30" | "sector" | "other";

export const OBSERVATION_FILTERS: Array<{ key: ObservationCategory; label: string }> = [
  { key: "all", label: "全部观察" },
  { key: "low_open", label: "低开防核" },
  { key: "bj30", label: "北交所30cm" },
  { key: "sector", label: "板块补充" },
];

export function classifyObservationItem(item: AuctionCandidateItem): Exclude<ObservationCategory, "all"> {
  if (item.is_sector_supplement) return "sector";
  if (item.symbol?.toUpperCase().endsWith(".BJ")) return "bj30";
  if (Array.isArray(item.strategy_tags) && item.strategy_tags.includes("r09_anti_nuke")) return "low_open";
  return "other";
}

export function observationCategoryLabel(item: AuctionCandidateItem): string {
  const cat = classifyObservationItem(item);
  if (cat === "sector") return "板块补充";
  if (cat === "bj30") return "北交所30cm";
  if (cat === "low_open") return "低开防核";
  return "盘口观察";
}

export function summarizeObservations(items: AuctionCandidateItem[], filter: ObservationCategory) {
  const counts: Record<ObservationCategory, number> = { all: items.length, low_open: 0, bj30: 0, sector: 0, other: 0 };
  for (const item of items) counts[classifyObservationItem(item)] += 1;
  const filtered = filter === "all" ? items : items.filter((item) => classifyObservationItem(item) === filter);
  const validChg = filtered
    .map((item) => item.auc_pct_chg)
    .filter((v): v is number => typeof v === "number" && Number.isFinite(v));
  const avgAucChg = validChg.length ? validChg.reduce((acc, v) => acc + v, 0) / validChg.length : null;
  const positiveCount = validChg.filter((v) => v > 0).length;
  return { counts, filtered, avgAucChg, positiveCount };
}

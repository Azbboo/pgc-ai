import type {
  StrategyArenaSummaryItem,
  StrategyId,
  StrategyLeaderboardRow,
  StrategyPerformancePayload,
  StrategyVersionRecord,
} from "@/types/terminal";

export type EvolutionGroupFilter = "all" | "auction" | "intraday" | "trend";
export type EvolutionSortKey = "return" | "win_rate" | "low_noodle";
export type EvolutionSubTab = "overview" | "matrix" | "evolution";

const DEFAULT_AUCTION_IDS = new Set<string>([
  "r08_weak_to_strong",
  "auction_hunter",
  "broken_board_rebound",
  "r03_leader_relay",
  "r09_anti_nuke",
]);

const DEFAULT_TREND_IDS = new Set<string>([
  "sector_resonance_trend",
  "inst_vcp_breakout",
  "trend_core_dip_v2",
  "consumer_dividend_rotation",
  "chan_structure_buy", "breakout_pullback_vcp",
]);

export function safeNum(val: number | null | undefined, fallback = 0): number {
  return typeof val === "number" && Number.isFinite(val) ? val : fallback;
}

export function pctTone(val: number | null | undefined): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return "text-ink2";
  if (val > 0) return "text-up";
  if (val < 0) return "text-down";
  return "text-ink1";
}

export function buildStrategyCategoryMap(
  strategies?: StrategyArenaSummaryItem[]
): Map<string, string> {
  const map = new Map<string, string>();
  if (!strategies) return map;
  for (const s of strategies) {
    if (s.strategy_id && s.category) {
      map.set(s.strategy_id, s.category);
    }
  }
  return map;
}

export function isAuctionStrategy(
  strategyId: string,
  categoryMap?: Map<string, string>
): boolean {
  const mapped = categoryMap?.get(strategyId);
  if (mapped && mapped !== "observation") return mapped === "auction";
  return DEFAULT_AUCTION_IDS.has(strategyId);
}

export function isTrendStrategy(
  strategyId: string,
  categoryMap?: Map<string, string>,
  strategyTrack?: string
): boolean {
  if (strategyTrack === "TREND_ROTATION") return true;
  const mapped = categoryMap?.get(strategyId);
  if (mapped && mapped !== "observation") return mapped === "trend_rotation";
  return DEFAULT_TREND_IDS.has(strategyId);
}

export function filterAndSortLeaderboard(
  rows: StrategyLeaderboardRow[],
  opts: {
    group: EvolutionGroupFilter;
    sortBy: EvolutionSortKey;
    categoryMap?: Map<string, string>;
  }
): StrategyLeaderboardRow[] {
  const filtered = rows.filter((r) => {
    if (opts.group === "all") return true;
    const tr = isTrendStrategy(r.strategy_id, opts.categoryMap, r.strategy_track);
    if (opts.group === "trend") return tr;
    const auc = isAuctionStrategy(r.strategy_id, opts.categoryMap);
    return opts.group === "auction" ? auc : !auc && !tr;
  });

  return [...filtered].sort((a, b) => {
    if (opts.sortBy === "win_rate") {
      return safeNum(b.win_rate) - safeNum(a.win_rate) || safeNum(b.portfolio_return_pct) - safeNum(a.portfolio_return_pct);
    }
    if (opts.sortBy === "low_noodle") {
      return safeNum(a.big_noodle_rate, 999) - safeNum(b.big_noodle_rate, 999) || safeNum(b.portfolio_return_pct) - safeNum(a.portfolio_return_pct);
    }
    return safeNum(b.portfolio_return_pct) - safeNum(a.portfolio_return_pct);
  });
}

export interface EvolutionKpiSummary {
  scopeTitle: string;
  scopeBadge: string;
  returnPct: number;
  finalWan: number;
  maxDdPct: number;
  savedDdPct: number;
  winRate: number;
  meatRate: number;
  avgClosePct: number;
  noodleRate: number;
  verifiedPicks: number;
  activeCount: number;
  shadowCount: number;
  isOverview: boolean;
  isSplitTrail: boolean;
  isAuction: boolean;
  primaryWinLabel: string;
  primaryMetricLabel: string;
  avgT0O2cPct: number;
  avgHoldDays: number;
  exitModeLabel: string;
}

export function computeEvolutionKpis(
  rows: StrategyLeaderboardRow[],
  focusedStrategyId: string
): EvolutionKpiSummary {
  const activeRows = rows.filter((r) => r.status === "ACTIVE");
  const shadowCount = rows.filter((r) => r.status === "SHADOW").length;
  const pool = activeRows.length > 0 ? activeRows : rows;

  if (focusedStrategyId !== "ALL") {
    const hit =
      rows.find((r) => r.strategy_id === focusedStrategyId && r.status === "ACTIVE") ??
      rows.find((r) => r.strategy_id === focusedStrategyId);
    if (hit) {
      const isSplit = hit.exit_mode === "split_trail";
      const isAuction = Boolean(hit.is_auction_strategy);
      return {
        scopeTitle: hit.strategy_name,
        scopeBadge: hit.version_tag,
        returnPct: safeNum(hit.portfolio_return_pct),
        finalWan: safeNum(hit.portfolio_final_wan, 100),
        maxDdPct: safeNum(hit.portfolio_max_dd_pct),
        savedDdPct: safeNum(hit.saved_dd_pct),
        winRate: safeNum(hit.win_rate),
        meatRate: safeNum(hit.meat_rate),
        avgClosePct: safeNum(hit.avg_close_pct),
        noodleRate: safeNum(hit.big_noodle_rate),
        verifiedPicks: safeNum(hit.verified_picks),
        activeCount: activeRows.length,
        shadowCount,
        isOverview: false,
        isSplitTrail: isSplit,
        isAuction,
        primaryWinLabel:
          hit.primary_win_label || (isSplit ? "策略平仓胜率" : isAuction ? "次日兑现胜率" : "次日收盘胜率"),
        primaryMetricLabel:
          hit.primary_metric_label || (isSplit ? "策略平仓均益" : isAuction ? "次日兑现均益" : "次日平均收盘收益"),
        avgT0O2cPct: safeNum(hit.avg_t0_o2c_pct),
        avgHoldDays: safeNum(hit.avg_hold_days, 1),
        exitModeLabel: hit.exit_mode_label || (isSplit ? "分批止盈波段" : isAuction ? "09:25竞价→次日收盘" : "次日收盘兑现"),
      };
    }
  }

  if (pool.length === 0) {
    return {
      scopeTitle: "全部策略总览",
      scopeBadge: "0套策略",
      returnPct: 0,
      finalWan: 100,
      maxDdPct: 0,
      savedDdPct: 0,
      winRate: 0,
      meatRate: 0,
      avgClosePct: 0,
      noodleRate: 0,
      verifiedPicks: 0,
      activeCount: 0,
      shadowCount,
      isOverview: true,
      isSplitTrail: false,
      isAuction: false,
      primaryWinLabel: "全池平均胜率",
      primaryMetricLabel: "全池策略均益",
      avgT0O2cPct: 0,
      avgHoldDays: 1,
      exitModeLabel: "分策略实盘口径",
    };
  }

  // Exclude 0-sample strategies so empty strategies do not dilute global averages
  const sampled = pool.filter((r) => safeNum(r.verified_picks) > 0);
  const avgPool = sampled.length > 0 ? sampled : pool;
  const leader = [...avgPool].sort((a, b) => safeNum(b.portfolio_return_pct) - safeNum(a.portfolio_return_pct))[0];
  const n = avgPool.length;
  const avgWin = avgPool.reduce((s, r) => s + safeNum(r.win_rate), 0) / n;
  const avgMeat = avgPool.reduce((s, r) => s + safeNum(r.meat_rate), 0) / n;
  const avgClose = avgPool.reduce((s, r) => s + safeNum(r.avg_close_pct), 0) / n;
  const avgNoodle = avgPool.reduce((s, r) => s + safeNum(r.big_noodle_rate), 0) / n;
  const avgSavedDd = avgPool.reduce((s, r) => s + safeNum(r.saved_dd_pct), 0) / n;
  const totalPicks = avgPool.reduce((s, r) => s + safeNum(r.verified_picks), 0);

  return {
    scopeTitle: "全部策略总览",
    scopeBadge: `${sampled.length}/${pool.length}套有样本`,
    returnPct: safeNum(leader.portfolio_return_pct),
    finalWan: safeNum(leader.portfolio_final_wan, 100),
    maxDdPct: safeNum(leader.portfolio_max_dd_pct),
    savedDdPct: avgSavedDd,
    winRate: avgWin,
    meatRate: avgMeat,
    avgClosePct: avgClose,
    noodleRate: avgNoodle,
    verifiedPicks: totalPicks,
    activeCount: pool.length,
    shadowCount,
    isOverview: true,
    isSplitTrail: false,
    isAuction: false,
    primaryWinLabel: "全池平均胜率",
    primaryMetricLabel: "全池策略均益",
    avgT0O2cPct: 0,
    avgHoldDays: 1,
    exitModeLabel: "已剔除0样本策略",
  };
}

/** Pick Top N ACTIVE leaders + all SHADOW series for clean multi-strategy race view (no 11-line spaghetti). */
export function selectCleanRaceSeries(
  equitySeries: StrategyPerformancePayload["equity_series"],
  leaderboard: StrategyLeaderboardRow[],
  opts?: { topN?: number; showAll?: boolean }
): StrategyPerformancePayload["equity_series"] {
  if (opts?.showAll) return equitySeries;
  const topN = Math.max(1, opts?.topN ?? 3);

  const rankedActiveIds = [...leaderboard]
    .filter((r) => r.status === "ACTIVE")
    .sort((a, b) => safeNum(b.portfolio_return_pct) - safeNum(a.portfolio_return_pct))
    .slice(0, topN)
    .map((r) => r.version_id);

  const topSet = new Set<string>(rankedActiveIds);
  const picked: StrategyPerformancePayload["equity_series"] = [];
  const seen = new Set<string>();

  // Preserve leaderboard rank order for Top N leaders
  for (const vid of rankedActiveIds) {
    const ser = equitySeries.find((s) => s.version_id === vid);
    if (ser && !seen.has(ser.version_id)) {
      picked.push(ser);
      seen.add(ser.version_id);
    }
  }
  // Append active SHADOW series for live A/B tracking
  for (const ser of equitySeries) {
    if (ser.status === "SHADOW" && !seen.has(ser.version_id)) {
      picked.push(ser);
      seen.add(ser.version_id);
    }
  }
  // Fallback if leaderboard version_ids did not match equity_series directly
  if (picked.length === 0) {
    for (const ser of equitySeries) {
      if (topSet.size === 0 || picked.length < topN) {
        picked.push(ser);
      }
    }
  }
  return picked;
}

export interface StrategyVersionGroup {
  strategy_id: StrategyId;
  strategy_name: string;
  activeVersionTag: string;
  shadowCount: number;
  retired: boolean;
  versions: StrategyVersionRecord[];
}

function versionStatusRank(status: StrategyVersionRecord["status"]): number {
  if (status === "ACTIVE") return 0;
  if (status === "SHADOW") return 1;
  return status === "RETIRED" ? 3 : 2;
}

export function groupVersionsByStrategy(
  versions: StrategyVersionRecord[],
  focusedStrategyId: string
): StrategyVersionGroup[] {
  const scoped =
    focusedStrategyId !== "ALL"
      ? versions.filter((v) => v.strategy_id === focusedStrategyId)
      : versions;

  const map = new Map<string, StrategyVersionRecord[]>();
  for (const v of scoped) {
    const arr = map.get(v.strategy_id) ?? [];
    arr.push(v);
    map.set(v.strategy_id, arr);
  }

  const groups: StrategyVersionGroup[] = [];
  for (const [sid, list] of map.entries()) {
    const sorted = [...list].sort((a, b) => {
      const rankDiff = versionStatusRank(a.status) - versionStatusRank(b.status);
      if (rankDiff !== 0) return rankDiff;
      return String(b.created_at || "").localeCompare(String(a.created_at || ""));
    });
    const active = sorted.find((x) => x.status === "ACTIVE");
    const shadowCount = sorted.filter((x) => x.status === "SHADOW").length;
    groups.push({
      strategy_id: sid as StrategyId,
      strategy_name: sorted[0]?.strategy_name || sid,
      activeVersionTag: active?.version_tag || "",
      shadowCount,
      retired: !active && !shadowCount,
      versions: sorted,
    });
  }
  groups.sort((a, b) => b.shadowCount - a.shadowCount || a.strategy_name.localeCompare(b.strategy_name, "zh-CN"));
  return groups;
}

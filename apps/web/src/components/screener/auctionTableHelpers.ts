import { fmtPct } from "@/lib/formatters";
import type {
  AuctionCandidateItem,
  AuctionSectorBoardItem,
  AuctionSectorGrade,
  AuctionStrategyFilter,
} from "@/types/callAuction";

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

export const STRATEGY_PILLS: Array<{ key: AuctionStrategyFilter; label: string }> = [
  { key: "all", label: "全部精选" },
  { key: "r08_weak_to_strong", label: "主线分歧弱转强" },
  { key: "auction_hunter", label: "竞价猎手抢筹" },
  { key: "r03_leader_relay", label: "主线龙头温和接力" },
  { key: "r09_anti_nuke", label: "断板低开防核反抽" },
];

export type TailBadgeMeta = {
  label: string;
  tone: "dump" | "fade" | "surge";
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
} as const;

export const TAIL_BLOCK_NOTE = "已拦截核心抢筹与S级";

// Discard internal codes in snapshot text without hiding market terms such as ETF.
const internalTokens = new Set([
  "severe_dump", "mild_fade", "tail_surge", "steady", "nan", "undefined", "infinity",
  "duckdb", "redis", "meoz", "api", "json", "object",
]);

export function auctionDisplayText(value?: string): string {
  if (typeof value !== "string") return "";
  const tokens = value.toLowerCase().match(/[a-z_]+/g);
  return tokens?.some((token) => internalTokens.has(token)) ? "" : value.trim();
}

export function displayStockName(item: { name?: string | null; code?: string | null; symbol: string }): string {
  return item.name?.trim() || item.code?.trim() || item.symbol;
}

export function auctionStrategyLabels(item: AuctionCandidateItem): string[] {
  const labels = item.strategy_labels;
  if (Array.isArray(labels) && labels.length && labels.every((v) => typeof v === "string")) {
    return labels.map(auctionDisplayText).filter(Boolean);
  }
  if (!Array.isArray(item.strategy_tags)) return [];
  const tags = item.strategy_tags;
  return STRATEGY_PILLS.filter(({ key }) => key !== "all" && tags.includes(key)).map(({ label }) => label);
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
  if (pattern !== "SEVERE_DUMP" && pattern !== "MILD_FADE" && pattern !== "TAIL_SURGE") return null;
  const badge = tailBadges[pattern];
  const { last60, drop } = tailChanges(item);
  const title = [
    auctionDisplayText(item.tail_summary),
    last60 && `尾60秒 ${last60}`,
    drop && `较09:20高点回落 ${drop}`,
    item.late_smash_zt && "09:24涨停尾段砸开",
    item.tail_hard_block && TAIL_BLOCK_NOTE,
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

export function sectorGradeMeta(
  score: number,
  explicitGrade?: string | null
): {
  grade: AuctionSectorGrade;
  label: string;
  badgeCls: string;
  barCls: string;
  textCls: string;
} {
  const safeScore = Number.isFinite(score) ? score : 0;
  const g: AuctionSectorGrade =
    explicitGrade === "S" || explicitGrade === "A" || explicitGrade === "B" || explicitGrade === "C"
      ? explicitGrade
      : safeScore >= 80
        ? "S"
        : safeScore >= 65
          ? "A"
          : safeScore >= 50
            ? "B"
            : "C";

  if (g === "S") {
    return {
      grade: "S",
      label: "绝对主线",
      badgeCls: "border-up/50 bg-up/15 text-up",
      barCls: "bg-up",
      textCls: "text-up",
    };
  }
  if (g === "A") {
    return {
      grade: "A",
      label: "强势发酵",
      badgeCls: "border-gold/50 bg-gold/15 text-gold",
      barCls: "bg-gold",
      textCls: "text-gold",
    };
  }
  if (g === "B") {
    return {
      grade: "B",
      label: "活跃轮动",
      badgeCls: "border-optic/45 bg-optic/15 text-optic",
      barCls: "bg-optic",
      textCls: "text-optic",
    };
  }
  return {
    grade: "C",
    label: "偏弱观察",
    badgeCls: "border-hairline bg-subtle text-ink2",
    barCls: "bg-ink2/45",
    textCls: "text-ink2",
  };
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

export function verdictBadge(item: AuctionCandidateItem): { label: string; cls: string } {
  if (item.is_sector_supplement) return { label: "板块领涨", cls: "border-optic/45 bg-optic/10 text-optic" };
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
    return (c.dual_ai_prob ?? c.hunter_score ?? 0) + (c.is_sector_supplement ? -100 : 0);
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

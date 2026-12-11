import type { AuctionCandidateItem, AuctionStrategyFilter } from "@/types/callAuction";

export type AuctionSortKey =
  | "after_auc_pct"
  | "cur_pct_chg"
  | "auc_pct_chg"
  | "score"
  | "auc_amt_yi"
  | "auc_to_pre_vol_pct";

export const STRATEGY_PILLS: Array<{ key: AuctionStrategyFilter; label: string }> = [
  { key: "all", label: "全部精选" },
  { key: "r08_weak_to_strong", label: "主线分歧弱转强" },
  { key: "auction_hunter", label: "竞价猎手抢筹" },
  { key: "r03_leader_relay", label: "主线龙头温和接力" },
  { key: "r09_anti_nuke", label: "断板低开防核反抽" },
];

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

export function verdictBadge(item: AuctionCandidateItem): { label: string; cls: string } {
  if (item.is_sector_supplement) return { label: "板块领涨", cls: "border-optic/45 bg-optic/10 text-optic" };
  const t = item.verdict_tier;
  if (t === "CORE_MEAT" || t === "S_PICK") return { label: "核心抢筹", cls: "border-up/50 bg-up/15 text-up" };
  if (t === "A_PICK") return { label: "A级精选", cls: "border-gold/50 bg-gold/15 text-gold" };
  if (t === "HIGH_RISK" || t === "REJECT") return { label: "风控规避", cls: "border-down/45 bg-down/10 text-down" };
  return { label: "盘口观察", cls: "border-hairline bg-subtle text-ink2" };
}

export function sortAuctionCandidates(
  candidates: AuctionCandidateItem[],
  sortKey: AuctionSortKey,
  sortAsc: boolean,
): AuctionCandidateItem[] {
  const valOf = (c: AuctionCandidateItem): number => {
    if (sortKey === "after_auc_pct") return c.after_auc_pct ?? -999;
    if (sortKey === "cur_pct_chg") return c.cur_pct_chg ?? -999;
    if (sortKey === "auc_pct_chg") return c.auc_pct_chg ?? -999;
    if (sortKey === "auc_amt_yi") return c.auc_amt_yi ?? 0;
    if (sortKey === "auc_to_pre_vol_pct") return c.auc_to_pre_vol_pct ?? 0;
    return (c.dual_ai_prob || c.hunter_score || 0) + (c.is_sector_supplement ? -100 : 0);
  };
  return [...candidates].sort((a, b) => {
    const diff = valOf(a) - valOf(b);
    return sortAsc ? diff : -diff;
  });
}

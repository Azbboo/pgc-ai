"use client";

import { Target } from "lucide-react";
import { AuctionTailBadge } from "@/components/screener/AuctionTailBadge";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { validTicker } from "@/lib/routes";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { AuctionCandidateItem } from "@/types/callAuction";
import styles from "./QuoteList.module.css";
import { buildAnchorTactical, positivePrice } from "./tacticalModel";

export function auctionAction(item: AuctionCandidateItem) {
  const { symbol, m_price, cur_price } = item;
  const price = positivePrice(m_price) ? m_price : cur_price;
  const levels = positivePrice(price) ? buildAnchorTactical(price) : null;
  if (!levels || !validTicker(symbol, "CN_A")) return null;
  return (
    <button
      type="button"
      aria-label="落入战术带"
      title={`锚定价 ${fmtPrice(levels.high)} · 防守 ${fmtPrice(levels.stop)} · 目标 ${fmtPrice(levels.target)}`}
      className="inline-flex h-6 items-center gap-0.5 rounded px-1 text-[10.5px] text-optic hover:bg-optic/10 focus-visible:bg-optic/10"
      onClick={(event) => {
        event.stopPropagation();
        useTerminalStore.getState().openTacticalSeed({ symbol, sourceLabel: "竞价推演", ...levels, navigate: false });
      }}
    >
      <Target size={12} aria-hidden />推演
    </button>
  );
}

export function AuctionRowDetails({ item, planned, tier, details, showMatch }: {
  item: AuctionCandidateItem;
  planned: boolean;
  tier: { cls: string; label: string };
  details: string;
  showMatch: boolean;
}) {
  const after = item.after_auc_pct;
  const tone = !after ? "bg-subtle text-ink2" : after > 0 ? "bg-up/15 text-up" : "bg-down/15 text-down";
  const showStrength = after != null && Number.isFinite(after);
  const plan = planned && <span className="shrink-0 font-sans font-semibold text-optic">计划内</span>;
  return (
    <span className="flex min-w-0 flex-1 flex-col gap-0.5">
      {showStrength && (
        <span className="flex flex-wrap items-center gap-x-1.5 whitespace-nowrap font-mono-num tabular-nums">
          <span className={`rounded px-1 font-semibold ${tone}`}>竞后 {fmtPct(after)}</span>
          <span>竞 {fmtPct(item.auc_pct_chg)}</span>
          {plan}
        </span>
      )}
      <span className={`${styles.auctionMeta} flex min-w-0 flex-wrap items-center gap-x-1 gap-y-0.5`}>
        {showMatch && <span className="text-gold">撮合</span>}
        {!showStrength && plan}
        <span className={`shrink-0 rounded px-1 ${tier.cls}`}>{tier.label}</span>
        <AuctionTailBadge item={item} />
        <span className="min-w-0 flex-1 truncate">{details}</span>
      </span>
    </span>
  );
}

"use client";

import { Target } from "lucide-react";
import { fmtPrice } from "@/lib/formatters";
import { validTicker } from "@/lib/routes";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { AuctionCandidateItem } from "@/types/callAuction";
import { buildAnchorTactical, positivePrice, roundedTacticalDraft, type TacticalDraft } from "./tacticalModel";

type Props = {
  symbol: string;
  sourceLabel: "参谋点位" | "提案点位" | "副驾驶点位" | "竞价推演" | "主线推演";
  levels: TacticalDraft;
};

export function TacticalLaunch({ symbol, sourceLabel, levels }: Props) {
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const prices = roundedTacticalDraft(levels);
  if (hidden || !prices || !validTicker(symbol.trim().toUpperCase(), "CN_A")) return null;
  const copilot = sourceLabel === "副驾驶点位";
  const theme = sourceLabel === "主线推演";
  const anchored = theme || sourceLabel === "竞价推演";
  const label = anchored ? "战术推演" : "落入战术带";
  const { low, high, stop, target } = prices;
  const range = fmtPrice(low) + (low === high ? "" : "–" + fmtPrice(high));
  const title = theme ? "带入现价展开K线战术推演"
    : (anchored ? "战术推演 · " : "") + "观察 " + range + " · 防守 " + fmtPrice(stop) + " · 目标 " + fmtPrice(target);
  return (
    <button
      type="button"
      title={title}
      aria-label={label}
      className={"inline-flex shrink-0 items-center justify-center gap-1 whitespace-nowrap border border-optic/30 bg-optic/10 font-semibold text-optic hover:bg-optic/20 " +
        (theme ? "h-7 w-7 rounded" : copilot ? "rounded-full px-2 py-1 text-[11px]" : "rounded-[5px] px-2 py-1 text-[11px]")}
      onClick={(event) => {
        event.stopPropagation();
        useTerminalStore.getState().openTacticalSeed({ symbol, sourceLabel, ...prices, navigate: !copilot });
      }}
    >
      <Target size={theme ? 14 : 12} />
      {!theme && label}
    </button>
  );
}

export function ThemeTacticalLaunch({ symbol, price }: { symbol: string; price?: number | null }) {
  const levels = positivePrice(price) ? buildAnchorTactical(price) : null;
  return levels && <TacticalLaunch symbol={symbol} sourceLabel="主线推演" levels={levels} />;
}

export function AuctionTacticalLaunch({ item }: { item: AuctionCandidateItem }) {
  const price = positivePrice(item.m_price) ? item.m_price : item.cur_price;
  const levels = positivePrice(price) ? buildAnchorTactical(price) : null;
  return levels && <TacticalLaunch symbol={item.symbol} sourceLabel="竞价推演" levels={levels} />;
}

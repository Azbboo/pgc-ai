"use client";

import { fmtPct, fmtPrice } from "@/lib/formatters";
import type {
  AuctionMatrixPayload,
  AuctionScanItem,
  BrokenBoardAuctionItem,
  BrokenBoardAuctionPayload,
} from "@/types/terminal";

export function aucStrengthBadgeCls(score: number): string {
  if (score >= 80) return "bg-up/15 text-up font-bold";
  if (score >= 65) return "bg-gold/15 text-gold font-semibold";
  if (score >= 45) return "bg-subtle text-ink2";
  return "bg-down/15 text-down font-semibold";
}

export function buildAuctionTooltip(item: {
  aucStrength?: number | null;
  aucSignal?: string | null;
  aucPct?: number | null;
  aucAmtYi?: number | null;
  aucVolRatio?: number | null;
  aucPrevVolPct?: number | null;
}): string {
  const parts: string[] = [];
  if (item.aucStrength != null && Number.isFinite(item.aucStrength)) {
    parts.push(`竞价强度 ${item.aucStrength} 分${item.aucSignal ? `（${item.aucSignal}）` : ""}`);
  }
  if (item.aucPct != null && Number.isFinite(item.aucPct)) {
    parts.push(`竞价涨幅 ${fmtPct(item.aucPct)}`);
  }
  if (item.aucAmtYi != null && Number.isFinite(item.aucAmtYi)) {
    parts.push(`竞价额 ${item.aucAmtYi.toFixed(2)}亿`);
  }
  if (item.aucVolRatio != null && Number.isFinite(item.aucVolRatio)) {
    parts.push(`量比 ${item.aucVolRatio.toFixed(1)}倍`);
  }
  if (item.aucPrevVolPct != null && Number.isFinite(item.aucPrevVolPct) && item.aucPrevVolPct > 0) {
    parts.push(`占昨量 ${item.aucPrevVolPct.toFixed(1)}%`);
  }
  return parts.join(" · ");
}

/** Check whether Beijing time is inside CN A-share 09:15~09:27 call-auction live window. */
export function isCnAuctionWindow(): boolean {
  const now = new Date();
  const utcMs = now.getTime() + now.getTimezoneOffset() * 60_000;
  const cn = new Date(utcMs + 8 * 3600_000);
  const day = cn.getDay();
  if (day === 0 || day === 6) return false;
  const mins = cn.getHours() * 60 + cn.getMinutes();
  return mins >= 9 * 60 + 15 && mins <= 9 * 60 + 27;
}

interface LeftAuctionListProps {
  mode: "matrix" | "all_strong" | "broken_rebound";
  brokenMode: "selected" | "all";
  matrixPayload?: AuctionMatrixPayload | null;
  auctionList: AuctionScanItem[];
  brokenPayload: BrokenBoardAuctionPayload | null;
  activeSymbol: string;
  onSelectStock: (symbol: string) => void;
  onContextMenu: (e: React.MouseEvent, symbol: string, name: string) => void;
}

function matrixTierBadge(tier: string): { label: string; cls: string } {
  if (tier === "CORE_MEAT" || tier === "S_PICK") return { label: "核心", cls: "bg-up/20 text-up" };
  if (tier === "A_PICK") return { label: "精选", cls: "bg-gold/20 text-gold" };
  if (tier === "HIGH_RISK" || tier === "REJECT") return { label: "规避", cls: "bg-down/15 text-down" };
  if (tier === "LOCKED_LIMIT") return { label: "一字", cls: "bg-gold/15 text-gold" };
  return { label: "观察", cls: "bg-subtle text-ink2" };
}

export function LeftAuctionList({
  mode,
  brokenMode,
  matrixPayload,
  auctionList,
  brokenPayload,
  activeSymbol,
  onSelectStock,
  onContextMenu,
}: LeftAuctionListProps) {
  if (mode === "matrix") {
    const items = matrixPayload?.candidates ?? [];
    if (items.length === 0) {
      return (
        <div className="space-y-1.5 px-3 py-8 text-center text-[11px] text-ink2">
          <div className="font-semibold text-ink1">当前暂无 09:25 竞价战法精选</div>
          <p>09:15~09:25 集合竞价期间会自动每 15 秒扫描并汇聚四套战法精选，也可前往「选股工作台」触发定格重算。</p>
        </div>
      );
    }

    return (
      <>
        {items.slice(0, 30).map((item) => {
          const active = item.symbol.toUpperCase() === activeSymbol.toUpperCase();
          const tb = matrixTierBadge(item.verdict_tier);
          const prob = Number.isFinite(item.dual_ai_prob) ? item.dual_ai_prob : item.hunter_score;
          return (
            <div
              key={item.symbol}
              onClick={() => onSelectStock(item.symbol)}
              onContextMenu={(e) => onContextMenu(e, item.symbol, item.name)}
              className={`cursor-pointer space-y-1 border-l-2 px-2 py-2 text-xs transition-colors duration-150 ${
                active ? "border-l-optic bg-optic/10" : "border-l-transparent hover:bg-subtle/75"
              }`}
            >
              <div className="grid grid-cols-12 items-center">
                <div className="col-span-6 flex min-w-0 items-center gap-1">
                  <span className={`font-mono-num shrink-0 rounded px-1 py-0 text-[9px] font-bold leading-tight ${tb.cls}`}>
                    {tb.label}
                  </span>
                  <span className="truncate font-semibold text-ink1">{item.name}</span>
                  <span
                    title={buildAuctionTooltip({
                      aucStrength: item.hunter_score,
                      aucSignal: item.strategy_labels[0] ?? "",
                      aucPct: item.auc_pct_chg,
                      aucAmtYi: item.auc_amt_yi,
                      aucVolRatio: item.auc_vol_ratio,
                      aucPrevVolPct: item.auc_to_pre_vol_pct,
                    })}
                    className={`font-mono-num shrink-0 rounded px-1 py-0 text-[9px] leading-tight ${aucStrengthBadgeCls(
                      prob
                    )}`}
                  >
                    {Math.round(prob)}分
                  </span>
                </div>
                <div className="font-mono-num col-span-2 text-right text-[10.5px] text-ink2">
                  {fmtPrice(item.m_price)}
                </div>
                <div className="col-span-4 text-right">
                  <span
                    className={`font-mono-num rounded px-1.5 py-0.5 text-[11px] font-semibold ${
                      item.auc_pct_chg >= 0 ? "bg-up/15 text-up" : "bg-down/15 text-down"
                    }`}
                  >
                    {fmtPct(item.auc_pct_chg)}
                  </span>
                </div>
              </div>
              <div className="flex items-center justify-between gap-1 text-[9.5px] text-ink2">
                <div className="flex min-w-0 items-center gap-1">
                  <span className="truncate rounded bg-subtle px-1 py-0.5 text-gold">
                    {item.sector_name || "主线"}
                  </span>
                  {item.strategy_labels[0] && (
                    <span className="truncate text-ink2">{item.strategy_labels[0]}</span>
                  )}
                </div>
                <span className="font-mono-num shrink-0">
                  {item.auc_amt_yi > 0 ? `${item.auc_amt_yi.toFixed(2)}亿` : ""}
                </span>
              </div>
            </div>
          );
        })}
      </>
    );
  }

  if (mode === "broken_rebound") {
    const items: BrokenBoardAuctionItem[] = brokenPayload?.items ?? [];
    if (items.length === 0) {
      return (
        <div className="space-y-1.5 px-3 py-8 text-center text-[11px] text-ink2">
          <div className="font-semibold text-ink1">
            {brokenMode === "selected" ? "当前暂无精选高胜率断板红开标的" : "当前暂无昨日断板且今日红开的标的"}
          </div>
          <p>
            {brokenMode === "selected"
              ? "可点击上方「全部红开」查看含首板微红与风险警示在内的全量断板股。"
              : "09:15~09:25 集合竞价期间会自动每 15 秒扫描昨日断板股红开弱转强。"}
          </p>
        </div>
      );
    }

    return (
      <>
        {items.map((item) => {
          const active = item.symbol.toUpperCase() === activeSymbol.toUpperCase();
          return (
            <div
              key={item.symbol}
              onClick={() => onSelectStock(item.symbol)}
              onContextMenu={(e) => onContextMenu(e, item.symbol, item.name)}
              className={`cursor-pointer space-y-1 border-l-2 px-2 py-2 text-xs transition-colors duration-150 ${
                active ? "border-l-gold bg-gold/10" : "border-l-transparent hover:bg-subtle/75"
              }`}
            >
              <div className="grid grid-cols-12 items-center">
                <div className="col-span-6 flex min-w-0 items-center gap-1">
                  <span
                    className={`font-mono-num shrink-0 rounded px-1 py-0 text-[9px] font-bold leading-tight ${
                      item.grade === "S"
                        ? "bg-up/20 text-up"
                        : item.grade === "A"
                        ? "bg-gold/20 text-gold"
                        : "bg-subtle text-ink2"
                    }`}
                  >
                    {item.grade}
                  </span>
                  <span className="truncate font-semibold text-ink1">{item.name}</span>
                  <span
                    title={buildAuctionTooltip({
                      aucStrength: item.aucStrength,
                      aucSignal: item.signal,
                      aucPct: item.aucPct,
                      aucAmtYi: item.aucAmtYi,
                      aucVolRatio: item.aucVolRatio,
                      aucPrevVolPct: item.aucPrevVolPct,
                    })}
                    className={`font-mono-num shrink-0 rounded px-1 py-0 text-[9px] leading-tight ${aucStrengthBadgeCls(
                      item.aucStrength
                    )}`}
                  >
                    竞{item.aucStrength}
                  </span>
                </div>
                <div className="font-mono-num col-span-2 text-right text-[10.5px] text-ink2">
                  {fmtPrice(item.matchPrice)}
                </div>
                <div className="col-span-4 text-right">
                  <span
                    className={`font-mono-num rounded px-1.5 py-0.5 text-[11px] font-semibold ${
                      item.aucPct >= 0 ? "bg-up/15 text-up" : "bg-down/15 text-down"
                    }`}
                  >
                    {fmtPct(item.aucPct)}
                  </span>
                </div>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-1 text-[9.5px]">
                <div className="flex flex-wrap items-center gap-1">
                  <span className="rounded bg-subtle px-1 py-0.5 text-ink2">{item.shapeTag}</span>
                  {item.riskFlags.map((rf) => (
                    <span
                      key={rf}
                      className="rounded bg-down/15 px-1 py-0.5 font-semibold text-down"
                    >
                      {rf}
                    </span>
                  ))}
                </div>
                <span className="font-mono-num text-ink2">
                  {item.aucAmtYi > 0 ? `${item.aucAmtYi.toFixed(2)}亿` : ""}
                </span>
              </div>
            </div>
          );
        })}
      </>
    );
  }

  return (
    <>
      {auctionList.map((item) => {
        const active = item.symbol.toUpperCase() === activeSymbol.toUpperCase();
        return (
          <div
            key={item.symbol}
            onClick={() => onSelectStock(item.symbol)}
            onContextMenu={(e) => onContextMenu(e, item.symbol, item.name)}
            className={`grid cursor-pointer grid-cols-12 items-center border-l-2 px-2 py-2 text-xs transition-colors duration-150 ${
              active ? "border-l-up bg-up/10" : "border-l-transparent hover:bg-subtle/75"
            }`}
          >
            <div className="col-span-5 min-w-0">
              <div className="flex items-center gap-1">
                <span className="truncate font-semibold text-ink1">{item.name}</span>
                {item.aucStrength != null && Number.isFinite(item.aucStrength) && (
                  <span
                    title={buildAuctionTooltip({
                      aucStrength: item.aucStrength,
                      aucSignal: item.signal,
                      aucPct: item.aucPct,
                      aucAmtYi: item.aucAmtYi,
                      aucVolRatio: item.aucVolRatio,
                      aucPrevVolPct: item.aucPrevVolPct,
                    })}
                    className={`font-mono-num shrink-0 rounded px-1 py-0 text-[9px] leading-tight ${aucStrengthBadgeCls(
                      item.aucStrength
                    )}`}
                  >
                    {item.aucStrength}分
                  </span>
                )}
              </div>
              <div className="flex items-center gap-1 text-[10px]">
                <span className="text-gold">{item.signal}</span>
                {item.aucAmtYi > 0 && (
                  <span className="font-mono-num text-ink2">{item.aucAmtYi.toFixed(2)}亿</span>
                )}
              </div>
            </div>
            <div className="font-mono-num col-span-3 text-right text-ink1">
              {fmtPrice(item.matchPrice)}
            </div>
            <div className="col-span-4 text-right">
              <span
                className={`font-mono-num rounded px-1.5 py-0.5 text-[11px] font-semibold ${
                  item.aucPct >= 0 ? "bg-up/15 text-up" : "bg-down/15 text-down"
                }`}
              >
                {fmtPct(item.aucPct)}
              </span>
            </div>
          </div>
        );
      })}
    </>
  );
}

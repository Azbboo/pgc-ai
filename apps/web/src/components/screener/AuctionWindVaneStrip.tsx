"use client";

import { InfoTip } from "@/components/shared/InfoTip";

import { useState } from "react";
import { ChevronDown, ChevronUp, Lock, ShieldAlert, TrendingUp, X } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { AuctionCandidateItem, AuctionWarningItem } from "@/types/callAuction";
import { displayStockName } from "./auctionTableHelpers";

type WindVaneTab = "bellwethers" | "nuclear" | "overheat";

interface AuctionWindVaneStripProps {
  bellwethers: AuctionCandidateItem[];
  nuclearWarnings: AuctionWarningItem[];
  overheatWarnings: AuctionWarningItem[];
  onSelectStock: (symbol: string) => void;
}

export function AuctionWindVaneStrip({
  bellwethers,
  nuclearWarnings,
  overheatWarnings,
  onSelectStock,
}: AuctionWindVaneStripProps) {
  const [openTab, setOpenTab] = useState<WindVaneTab | null>(null);

  if (!bellwethers.length && !nuclearWarnings.length && !overheatWarnings.length) return null;

  const toggleTab = (tab: WindVaneTab) => {
    setOpenTab((cur) => (cur === tab ? null : tab));
  };

  return (
    <div className="pgc-wind-vane mt-2 shrink-0 rounded-subtle bg-panel/75 px-3 py-2 text-[11px]">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <div className="flex min-w-0 items-center gap-2">
          <button
            type="button"
            onClick={() => toggleTab("bellwethers")}
            className={`inline-flex shrink-0 items-center gap-1 rounded-subtle border px-1.5 py-0.5 font-semibold transition-colors ${
              openTab === "bellwethers"
                ? "border-gold bg-gold/20 text-gold"
                : "border-gold/40 bg-gold/10 text-gold hover:border-gold"
            }`}
          >
            <Lock className="h-3 w-3" />
            <span>一字风向标</span>
            <span className="font-mono-num tabular-nums">({bellwethers.length})</span>
            {bellwethers.length > 0 &&
              (openTab === "bellwethers" ? (
                <ChevronUp className="h-3 w-3" />
              ) : (
                <ChevronDown className="h-3 w-3" />
              ))}
          </button>
          <div className="hidden items-center gap-1 xl:flex">
            {bellwethers.slice(0, 3).map((b) => (
              <button
                key={b.symbol}
                type="button"
                onClick={() => onSelectStock(b.symbol)}
                className="inline-flex items-center gap-1 rounded-subtle bg-subtle/80 px-1.5 py-0.5 text-[10px] hover:bg-subtle"
              >
                <span className="font-semibold text-ink1 font-mono-num tabular-nums">{displayStockName(b)}</span>
                {b.sector_name && <span className="text-ink2">{b.sector_name}</span>}
              </button>
            ))}
            {bellwethers.length === 0 && <span className="text-[10px] text-ink2">暂无</span>}
          </div>
        </div>

        <span className="hidden h-3 w-px bg-hairline sm:inline-block" />

        <div className="flex min-w-0 items-center gap-2">
          <button
            type="button"
            onClick={() => toggleTab("nuclear")}
            className={`inline-flex shrink-0 items-center gap-1 rounded-subtle border px-1.5 py-0.5 font-semibold transition-colors ${
              openTab === "nuclear"
                ? "border-down bg-down/20 text-down"
                : "border-down/35 bg-down/10 text-down hover:border-down"
            }`}
          >
            <ShieldAlert className="h-3 w-3" />
            <span>竞价低开</span>
            <span className="font-mono-num tabular-nums">({nuclearWarnings.length})</span>
            {nuclearWarnings.length > 0 &&
              (openTab === "nuclear" ? (
                <ChevronUp className="h-3 w-3" />
              ) : (
                <ChevronDown className="h-3 w-3" />
              ))}
          </button>
          <div className="hidden items-center gap-1 lg:flex">
            {nuclearWarnings.slice(0, 2).map((w) => (
              <button
                key={w.symbol}
                type="button"
                onClick={() => onSelectStock(w.symbol)}
                className="inline-flex items-center gap-1 rounded-subtle bg-down/10 px-1.5 py-0.5 text-[10px] hover:bg-down/20"
              >
                <span className="font-medium text-ink1 font-mono-num tabular-nums">{displayStockName(w)}</span>
                <span className="font-mono-num tabular-nums text-down">{fmtPct(w.auc_pct_chg)}</span>
              </button>
            ))}
            {nuclearWarnings.length === 0 && <span className="text-[10px] text-ink2">无核单</span>}
          </div>
        </div>

        <span className="hidden h-3 w-px bg-hairline sm:inline-block" />

        <div className="flex min-w-0 items-center gap-2">
          <button
            type="button"
            onClick={() => toggleTab("overheat")}
            className={`inline-flex shrink-0 items-center gap-1 rounded-subtle border px-1.5 py-0.5 font-semibold transition-colors ${
              openTab === "overheat"
                ? "border-purpleWarn bg-purpleWarn/20 text-purpleWarn"
                : "border-purpleWarn/35 bg-purpleWarn/10 text-purpleWarn hover:border-purpleWarn"
            }`}
          >
            <TrendingUp className="h-3 w-3" />
            <span>大幅高开</span>
            <span className="font-mono-num tabular-nums">({overheatWarnings.length})</span>
            {overheatWarnings.length > 0 &&
              (openTab === "overheat" ? (
                <ChevronUp className="h-3 w-3" />
              ) : (
                <ChevronDown className="h-3 w-3" />
              ))}
          </button>
          <div className="hidden items-center gap-1 lg:flex">
            {overheatWarnings.slice(0, 2).map((w) => (
              <button
                key={w.symbol}
                type="button"
                onClick={() => onSelectStock(w.symbol)}
                className="inline-flex items-center gap-1 rounded-subtle bg-purpleWarn/10 px-1.5 py-0.5 text-[10px] hover:bg-purpleWarn/20"
              >
                <span className="font-medium text-ink1 font-mono-num tabular-nums">{displayStockName(w)}</span>
                <span className="font-mono-num tabular-nums text-up">{fmtPct(w.auc_pct_chg)}</span>
              </button>
            ))}
            {overheatWarnings.length === 0 && <span className="text-[10px] text-ink2">无过热</span>}
          </div>
        </div>
      </div>

      {openTab && (
        <div className="mt-2 rounded-subtle border border-hairline bg-rail/90 p-2">
          <div className="mb-1.5 flex items-center justify-between text-[11px]">
            <div className="flex items-center font-semibold text-ink1">
              {openTab === "bellwethers" ? "一字涨停" : openTab === "nuclear" ? "跌停低开" : "大幅高开"}
              <InfoTip label="风向说明" content={openTab === "bellwethers"
                ? "一字封板，仅观察板块高度与情绪。"
                : openTab === "nuclear" ? "留意情绪传导与板块补跌。" : "高开幅度较大，留意兑现回落。"} />
            </div>
            <button
              type="button"
              onClick={() => setOpenTab(null)}
              className="rounded-subtle p-0.5 text-ink2 hover:bg-subtle hover:text-ink1"
              aria-label="收起风向详情"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>

          {openTab === "bellwethers" ? (
            bellwethers.length === 0 ? (
              <div className="py-1 text-[11px] text-ink2">当前暂无一字涨停封死标的</div>
            ) : (
              <div className="flex flex-wrap gap-2">
                {bellwethers.map((b) => (
                  <button
                    key={b.symbol}
                    type="button"
                    onClick={() => onSelectStock(b.symbol)}
                    className="inline-flex items-center gap-2 rounded-subtle border border-gold/40 bg-gold/10 px-2 py-1 text-[11px] hover:border-gold"
                  >
                    <span className="font-semibold text-ink1 font-mono-num tabular-nums">{displayStockName(b)}</span>
                    {b.sector_name && <span className="text-ink2">{b.sector_name}</span>}
                    <span className="font-mono-num tabular-nums font-bold text-up">{fmtPct(b.auc_pct_chg)}</span>
                  </button>
                ))}
              </div>
            )
          ) : openTab === "nuclear" ? (
            nuclearWarnings.length === 0 ? (
              <div className="py-1 text-[11px] text-ink2">早盘暂无跌停级核单</div>
            ) : (
              <div className="flex flex-wrap gap-2">
                {nuclearWarnings.map((w) => (
                  <button
                    key={w.symbol}
                    type="button"
                    onClick={() => onSelectStock(w.symbol)}
                    className="inline-flex items-center gap-2 rounded-subtle border border-down/35 bg-down/10 px-2 py-1 text-[11px] hover:border-down"
                  >
                    <span className="font-semibold text-ink1 font-mono-num tabular-nums">{displayStockName(w)}</span>
                    <span className="font-mono-num tabular-nums font-bold text-down">{fmtPct(w.auc_pct_chg)}</span>
                    <span className="font-mono-num tabular-nums text-[10px] text-ink2">{Number.isFinite(w.auc_amt_yi) ? `${w.auc_amt_yi.toFixed(2)}亿` : "待核"}</span>
                  </button>
                ))}
              </div>
            )
          ) : overheatWarnings.length === 0 ? (
            <div className="py-1 text-[11px] text-ink2">暂无过度一致性高开标的</div>
          ) : (
            <div className="flex flex-wrap gap-2">
              {overheatWarnings.map((w) => (
                <button
                  key={w.symbol}
                  type="button"
                  onClick={() => onSelectStock(w.symbol)}
                  className="inline-flex items-center gap-2 rounded-subtle border border-purpleWarn/35 bg-purpleWarn/10 px-2 py-1 text-[11px] hover:border-purpleWarn"
                >
                  <span className="font-semibold text-ink1 font-mono-num tabular-nums">{displayStockName(w)}</span>
                  <span className="font-mono-num tabular-nums font-bold text-up">{fmtPct(w.auc_pct_chg)}</span>
                  <span className="font-mono-num tabular-nums text-[10px] text-ink2">{Number.isFinite(w.auc_amt_yi) ? `${w.auc_amt_yi.toFixed(2)}亿` : "待核"}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

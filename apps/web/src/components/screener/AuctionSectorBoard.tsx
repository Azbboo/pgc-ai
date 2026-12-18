"use client";

import { useMemo, useState } from "react";
import { Flame, Layers, Search, X } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { AuctionSectorBoardItem } from "@/types/callAuction";
import {
  SECTOR_SORT_OPTIONS,
  filterAndSortSectors,
  resolveSectorStrengthScore,
  sectorGradeMeta,
  type AuctionSectorSortKey,
} from "./auctionTableHelpers";

interface AuctionSectorBoardProps {
  sectors: AuctionSectorBoardItem[];
  selectedSector: string | null;
  allCandidateCount: number;
  onSelectSector: (themeCode: string | null) => void;
}

export function AuctionSectorBoard({
  sectors,
  selectedSector,
  allCandidateCount,
  onSelectSector,
}: AuctionSectorBoardProps) {
  const [query, setQuery] = useState("");
  const [sortKey, setSortKey] = useState<AuctionSectorSortKey>("strength");

  const visibleSectors = useMemo(
    () => filterAndSortSectors(sectors, query, sortKey),
    [sectors, query, sortKey],
  );

  return (
    <aside className="flex w-full shrink-0 flex-col rounded-[var(--desk-round)] border border-hairline bg-panel max-lg:max-h-[45dvh] lg:h-full lg:w-[238px] xl:w-[296px]">
      <div className="shrink-0 space-y-2 p-2.5">
        <div className="flex items-center justify-between gap-1.5">
          <div className="flex items-center gap-1.5 text-xs font-bold text-ink1">
            <Flame className="h-3.5 w-3.5 text-up" />
            <span>竞价板块强度榜</span>
          </div>
          <span className="font-mono-num tabular-nums text-[10px] text-ink2">
            共 {sectors.length} 方向
          </span>
        </div>

        <div className="flex items-center gap-1.5">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-ink2" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜板块/概念…"
              aria-label="筛选竞价板块"
              className="w-full rounded border border-hairline bg-panel py-1 pl-6 pr-6 text-[11px] text-ink1 placeholder:text-ink2/70 focus:border-optic focus:outline-none"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery("")}
                aria-label="清空板块搜索"
                className="absolute right-1.5 top-1/2 -translate-y-1/2 text-ink2 hover:text-ink1"
              >
                <X className="h-3 w-3" />
              </button>
            )}
          </div>
        </div>

        <div className="flex items-center justify-between gap-1">
          <div className="flex items-center gap-1">
            {SECTOR_SORT_OPTIONS.map((opt) => (
              <button
                key={opt.key}
                type="button"
                onClick={() => setSortKey(opt.key)}
                className={`rounded border px-1.5 py-0.5 text-[10px] transition-colors ${
                  sortKey === opt.key
                    ? "border-optic/60 bg-optic/15 font-semibold text-optic"
                    : "border-hairline bg-panel/60 text-ink2 hover:text-ink1"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
          <span className="text-[9.5px] text-ink2">0~100分制</span>
        </div>

        <button
          type="button"
          onClick={() => onSelectSector(null)}
          className={`flex w-full items-center justify-between rounded-[5px] border px-2.5 py-1.5 text-[11px] transition-colors ${
            selectedSector === null
              ? "border-optic/60 bg-optic/15 font-bold text-optic"
              : "border-hairline bg-panel/70 text-ink1 hover:border-optic/50"
          }`}
        >
          <span className="flex items-center gap-1.5">
            <Layers className="h-3.5 w-3.5" />
            <span>全部主线精选</span>
          </span>
          {allCandidateCount > 0 && (
            <span className="font-mono-num tabular-nums rounded bg-rail px-1.5 py-0.5 text-[10px] text-ink2">
              {allCandidateCount} 只
            </span>
          )}
        </button>
      </div>

      <div className="max-h-[240px] flex-1 overflow-y-auto lg:max-h-none">
        {visibleSectors.length === 0 ? (
          <div className="px-3 py-8 text-center text-[11px] text-ink2">
            {sectors.length === 0 ? "暂缺可核对的板块竞价记录" : "未找到匹配的板块方向"}
          </div>
        ) : (
          visibleSectors.map((sec, idx) => {
            const isSelected =
              selectedSector === sec.theme_code || selectedSector === sec.theme_name;
            const score = resolveSectorStrengthScore(sec);
            const meta = sectorGradeMeta(score, sec.strength_grade);
            const netWan = Number.isFinite(sec.auc_net) ? sec.auc_net / 1e4 : 0;
            const avgAuc = Number.isFinite(sec.avg_chg) ? sec.avg_chg : 0;
            const prem =
              typeof sec.after_auc_premium === "number" && Number.isFinite(sec.after_auc_premium)
                ? sec.after_auc_premium
                : null;
            const candCnt = typeof sec.candidate_cnt === "number" ? sec.candidate_cnt : 0;

            return (
              <button
                key={sec.theme_code}
                type="button"
                onClick={() => onSelectSector(isSelected ? null : sec.theme_code)}
                className={`my-0.5 w-full rounded-[5px] border-l-2 px-2.5 py-2 text-left transition-colors ${
                  isSelected
                    ? "border-l-optic bg-optic/10"
                    : "border-l-transparent hover:bg-subtle/60"
                }`}
              >
                <div className="flex items-center justify-between gap-1.5">
                  <div className="flex min-w-0 items-center gap-1">
                    <span className="font-mono-num tabular-nums w-4 shrink-0 text-[10px] text-ink2">
                      {idx + 1}
                    </span>
                    <span
                      className={`font-mono-num tabular-nums shrink-0 rounded border px-1 py-0 text-[9.5px] font-bold leading-tight ${meta.badgeCls}`}
                    >
                      {meta.grade}
                    </span>
                    <span className="truncate text-[11.5px] font-semibold text-ink1">
                      {sec.theme_name}
                    </span>
                  </div>
                  <span className={`font-mono-num tabular-nums shrink-0 text-[11.5px] font-bold ${meta.textCls}`}>
                    {score}分
                  </span>
                </div>

                <div className="mt-1 h-[3px] w-full overflow-hidden rounded-full bg-subtle">
                  <div
                    className={`h-full rounded-full transition-all ${meta.barCls}`}
                    style={{ width: `${Math.max(4, Math.min(100, score))}%` }}
                  />
                </div>

                <div className="font-mono-num tabular-nums mt-1 flex items-center justify-between gap-1 text-[10px] text-ink2">
                  <span>
                    抢<b className="text-ink1">{sec.strong_cnt}</b>/{sec.stock_count}
                  </span>
                  <span>
                    竞<b className={avgAuc >= 0 ? "text-up" : "text-down"}>{fmtPct(avgAuc)}</b>
                  </span>
                  {sec.has_net_data || Math.abs(netWan) >= 1 ? (
                    <span className={netWan >= 0 ? "text-up" : "text-down"}>
                      {netWan >= 0 ? "+" : ""}
                      {netWan.toFixed(0)}万
                    </span>
                  ) : (
                    <span>{Number.isFinite(sec.avg_vr) ? `量${sec.avg_vr.toFixed(1)}倍` : "待核"}</span>
                  )}
                </div>

                {(prem !== null ||
                  candCnt > 0 ||
                  sec.is_burst_anomaly ||
                  sec.is_emerging_small ||
                  sec.is_fake_strong) && (
                  <div className="mt-1 flex flex-wrap items-center gap-1 text-[9.5px]">
                    {prem !== null && (
                      <span
                        className={`font-mono-num tabular-nums rounded px-1 py-0 font-semibold ${
                          prem >= 0 ? "bg-up/15 text-up" : "bg-down/15 text-down"
                        }`}
                      >
                        差{prem >= 0 ? "+" : ""}
                        {prem.toFixed(2)} 点
                      </span>
                    )}
                    {candCnt > 0 && (
                      <span className="font-mono-num tabular-nums rounded bg-gold/15 px-1 py-0 font-semibold text-gold">
                        精选{candCnt}
                      </span>
                    )}
                    {sec.is_burst_anomaly && (
                      <span className="rounded bg-up/15 px-1 py-0 font-semibold text-up">
                        爆量{sec.burst_ratio ? `${sec.burst_ratio}x` : ""}
                      </span>
                    )}
                    {sec.is_emerging_small && (
                      <span className="rounded bg-optic/15 px-1 py-0 font-semibold text-optic">
                        小容量
                      </span>
                    )}
                    {sec.is_fake_strong && (
                      <span className="rounded bg-purpleWarn/15 px-1 py-0 font-semibold text-purpleWarn">
                        谨防虚强
                      </span>
                    )}
                  </div>
                )}
              </button>
            );
          })
        )}
      </div>
    </aside>
  );
}

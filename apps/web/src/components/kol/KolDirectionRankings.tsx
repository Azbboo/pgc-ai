"use client";

import { Flame } from "lucide-react";
import type { Dispatch, SetStateAction } from "react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import type { KolHotDirectionItem, KolStanceCounts } from "@/types/terminal";

export function RiskFlag({ label }: { label: string }) {
  const dot = label.includes("明灯") ? "bg-purpleWarn" : label.includes("过热") ? "bg-up" : "bg-gold";
  return (
    <span className="inline-flex items-center gap-1 rounded border border-hairline px-1.5 py-0.5 text-[10px] text-ink1">
      <span aria-hidden className={`size-[5px] rounded-full ${dot}`} />
      {label}
    </span>
  );
}

export function StanceDistributionBar({ counts }: { counts: KolStanceCounts }) {
  const total = Math.max(
    1,
    counts.BULL + counts.PULLBACK + counts.DIVERGE + counts.BEAR
  );
  const pct = (v: number) => `${Math.round((v / total) * 100)}%`;
  return (
    <div className="space-y-1">
      <div className="flex h-1 w-full overflow-hidden rounded-full bg-subtle">
        {counts.BULL > 0 && <div className="bg-up" style={{ width: pct(counts.BULL) }} />}
        {counts.PULLBACK > 0 && <div className="bg-gold" style={{ width: pct(counts.PULLBACK) }} />}
        {counts.DIVERGE > 0 && <div className="bg-ink2/50" style={{ width: pct(counts.DIVERGE) }} />}
        {counts.BEAR > 0 && <div className="bg-down" style={{ width: pct(counts.BEAR) }} />}
      </div>
      <div className="font-mono-num flex flex-wrap gap-2 text-[10px] text-ink2">
        <span>多{counts.BULL}</span>
        <span>吸{counts.PULLBACK}</span>
        <span>歧{counts.DIVERGE}</span>
        <span>避{counts.BEAR}</span>
      </div>
    </div>
  );
}

export function KolDirectionRankings({
  loading, filteredDirections, selectedDirection, setSelectedDirection, inspectStock,
}: {
  loading: boolean;
  filteredDirections: KolHotDirectionItem[];
  selectedDirection: string | null;
  setSelectedDirection: Dispatch<SetStateAction<string | null>>;
  inspectStock: (symbol: string, ctx?: QuickViewQueueContext) => void;
}) {
  return (
    <div className="panel-card flex min-h-0 flex-col gap-2 p-3 lg:col-span-5">
      <div className="flex items-center justify-between border-b border-hairline pb-2">
        <div className="flex items-center gap-1.5 font-bold text-ink1">
          <Flame className="h-4 w-4 text-up" />
          热议方向榜
        </div>
        <span className="text-[10.5px] text-ink2">点击方向筛选个股</span>
      </div>

      <div className="min-h-0 flex-1 space-y-2 overflow-y-auto pr-1">
        {loading ? (
          <div className="py-10 text-center text-ink2">加载热议方向中...</div>
        ) : filteredDirections.length === 0 ? (
          <div className="py-10 text-center text-ink2">当前窗口暂无满足条件的热议方向</div>
        ) : (
          filteredDirections.map((d) => {
            const active = selectedDirection === d.direction_name;
            return (
              <div
                key={d.direction_name}
                role="button"
                aria-pressed={active}
                tabIndex={0}
                onClick={() =>
                  setSelectedDirection((prev) =>
                    prev === d.direction_name ? null : d.direction_name
                  )
                }
                onKeyDown={(e) => {
                  if (e.target !== e.currentTarget) return;
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setSelectedDirection((prev) =>
                      prev === d.direction_name ? null : d.direction_name
                    );
                  }
                }}
                className={`w-full cursor-pointer rounded-lg border p-2.5 text-left transition-colors ${
                  active
                    ? "border-optic/60 bg-optic/10"
                    : "border-hairline bg-subtle/40 hover:border-hairline/80 hover:bg-subtle/80"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-1.5">
                    <span className="font-mono-num inline-flex h-5 w-5 shrink-0 items-center justify-center rounded bg-panel text-[10.5px] font-bold text-ink1">
                      {d.rank}
                    </span>
                    <span className="truncate font-bold text-ink1">{d.direction_name}</span>
                    <span className="shrink-0 rounded border border-hairline bg-panel px-1 py-0.5 text-[9.5px] text-ink2">
                      {d.direction_source}
                    </span>
                  </div>
                  <div className="font-mono-num flex shrink-0 items-center gap-2 text-[11px]">
                    {d.sector_gain_pct !== 0 && (
                      <span className={d.sector_gain_pct >= 0 ? "text-up" : "text-down"}>
                        {fmtPct(d.sector_gain_pct)}
                      </span>
                    )}
                    <span className="rounded border border-hairline px-1.5 py-0.5 font-medium text-ink1">
                      热 {fmtPrice(d.consensus_score, 1)}
                    </span>
                  </div>
                </div>

                <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[10.5px] text-ink2">
                  <span className="font-mono-num">
                    {d.unique_authors} 位独立选手（S·A {d.sa_author_count}）· {d.stock_count} 只票 · {d.mention_count} 评
                  </span>
                  {d.risk_flags.length > 0 && (
                    <div className="flex flex-wrap gap-1">
                      {d.risk_flags.map((rf) => (
                        <RiskFlag key={rf} label={rf} />
                      ))}
                    </div>
                  )}
                </div>

                <div className="mt-1.5">
                  <StanceDistributionBar counts={d.stance_counts} />
                </div>

                {d.leading_stocks.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1">
                    {d.leading_stocks.map((ls) => (
                      <button
                        key={ls.symbol}
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          inspectStock(ls.symbol, {
                            title: `${d.direction_name} · 核心龙头`,
                            items: d.leading_stocks.map((x) => ({
                              symbol: x.symbol,
                              name: x.stock_name,
                            })),
                          });
                        }}
                        title="点击查看个股K线与情报详情"
                        className="font-mono-num rounded border border-hairline bg-panel px-1.5 py-0.5 text-[10px] text-ink1 hover:border-optic hover:text-optic"
                      >
                        {ls.stock_name}{" "}
                        <span className={ls.pct_chg >= 0 ? "text-up" : "text-down"}>
                          {fmtPct(ls.pct_chg)}
                        </span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}

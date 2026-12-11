"use client";

import { Flame, Lock, ShieldAlert, TrendingUp, X } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type {
  AuctionCandidateItem,
  AuctionSectorBoardItem,
  AuctionSectorHistoryPayload,
  AuctionWarningItem,
} from "@/types/callAuction";
import { AuctionSectorTrendChart } from "./AuctionCharts";

interface AuctionSectorBoardProps {
  sectors: AuctionSectorBoardItem[];
  selectedSector: string | null;
  sectorHistory: AuctionSectorHistoryPayload | null;
  sectorHistoryLoading: boolean;
  onSelectSector: (themeCode: string | null) => void;
  nuclearWarnings: AuctionWarningItem[];
  overheatWarnings: AuctionWarningItem[];
  bellwethers: AuctionCandidateItem[];
  onSelectStock: (symbol: string) => void;
}

export function AuctionSectorBoard({
  sectors,
  selectedSector,
  sectorHistory,
  sectorHistoryLoading,
  onSelectSector,
  nuclearWarnings,
  overheatWarnings,
  bellwethers,
  onSelectStock,
}: AuctionSectorBoardProps) {
  const activeSectorObj = selectedSector
    ? sectors.find((s) => s.theme_code === selectedSector || s.theme_name === selectedSector)
    : null;

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 gap-3 xl:grid-cols-12">
        <div className="rounded-lg border border-hairline bg-panel p-3 xl:col-span-8">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-xs font-bold text-ink1">
              <Flame className="h-3.5 w-3.5 text-up" />
              <span>09:25 竞价概念题材强度榜（10~20 分 · 点板块联动个股与 10 日走势）</span>
            </div>
            <div className="flex items-center gap-2">
              {selectedSector && (
                <button
                  type="button"
                  onClick={() => onSelectSector(null)}
                  className="flex items-center gap-0.5 rounded border border-optic/50 bg-optic/15 px-1.5 py-0.5 text-[10px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
                >
                  <X className="h-3 w-3" />
                  清除板块筛选
                </button>
              )}
              <span className="font-mono-num text-[10.5px] text-ink2">
                共 {sectors.length} 个活跃方向
              </span>
            </div>
          </div>

          {sectors.length === 0 ? (
            <div className="rounded border border-dashed border-hairline px-3 py-6 text-center text-[11px] text-ink2">
              当前暂无满足口径的主线题材竞价切片
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {sectors.slice(0, 12).map((sec) => {
                const isSelected =
                  selectedSector === sec.theme_code || selectedSector === sec.theme_name;
                const netWan = Number.isFinite(sec.auc_net) ? sec.auc_net / 1e4 : 0;
                const avgAuc = Number.isFinite(sec.avg_chg) ? sec.avg_chg : 0;
                const avgLive =
                  typeof sec.avg_live_chg === "number" && Number.isFinite(sec.avg_live_chg)
                    ? sec.avg_live_chg
                    : null;
                const prem =
                  typeof sec.after_auc_premium === "number" && Number.isFinite(sec.after_auc_premium)
                    ? sec.after_auc_premium
                    : null;

                const toneCls = isSelected
                  ? "border-optic bg-optic/15 ring-1 ring-optic/50"
                  : sec.sector_score >= 16
                    ? "border-up/45 bg-up/10 hover:border-up"
                    : sec.sector_score >= 13
                      ? "border-gold/40 bg-gold/5 hover:border-gold"
                      : "border-hairline bg-subtle/40 hover:border-optic/50";

                return (
                  <button
                    key={sec.theme_code}
                    type="button"
                    onClick={() => onSelectSector(isSelected ? null : sec.theme_code)}
                    className={`rounded border px-2.5 py-2 text-left text-[11px] transition-colors ${toneCls}`}
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="truncate font-bold text-ink1">{sec.theme_name}</span>
                      <span className="font-mono-num shrink-0 rounded bg-panel px-1.5 py-0.5 text-[10px] font-bold text-up">
                        {sec.sector_score}分
                      </span>
                    </div>

                    <div className="font-mono-num mt-1 flex items-center justify-between text-[10px] text-ink2">
                      <span>
                        抢筹 <b className="text-ink1">{sec.strong_cnt}</b>/{sec.stock_count} 家
                      </span>
                      {sec.has_net_data || Math.abs(netWan) >= 1 ? (
                        <span className={netWan >= 0 ? "text-up" : "text-down"}>
                          净额 {netWan >= 0 ? "+" : ""}
                          {netWan.toFixed(0)}万
                        </span>
                      ) : (
                        <span>量比 {sec.avg_vr.toFixed(1)}x</span>
                      )}
                    </div>

                    <div className="font-mono-num mt-1 flex items-center justify-between border-t border-hairline/60 pt-1 text-[10px]">
                      <span className="text-ink2">
                        竞{" "}
                        <b className={avgAuc >= 0 ? "text-up" : "text-down"}>{fmtPct(avgAuc)}</b>
                        {avgLive !== null && (
                          <>
                            {" → "}实{" "}
                            <b className={avgLive >= 0 ? "text-up" : "text-down"}>
                              {fmtPct(avgLive)}
                            </b>
                          </>
                        )}
                      </span>
                      {prem !== null && (
                        <span
                          className={`rounded px-1 py-0.5 text-[9.5px] font-bold ${
                            prem >= 0 ? "bg-up/15 text-up" : "bg-down/15 text-down"
                          }`}
                        >
                          溢{prem >= 0 ? "+" : ""}
                          {prem.toFixed(2)}%
                        </span>
                      )}
                    </div>

                    {(sec.is_burst_anomaly || sec.is_emerging_small || sec.is_fake_strong) && (
                      <div className="mt-1 flex flex-wrap items-center gap-1 text-[9.5px]">
                        {sec.is_burst_anomaly && (
                          <span className="rounded bg-up/15 px-1 py-0.5 font-semibold text-up">
                            爆量突围{sec.burst_ratio ? ` ${sec.burst_ratio}x` : ""}
                          </span>
                        )}
                        {sec.is_emerging_small && (
                          <span className="rounded bg-optic/15 px-1 py-0.5 font-semibold text-optic">
                            小容量突围
                          </span>
                        )}
                        {sec.is_fake_strong && (
                          <span className="rounded bg-purpleWarn/15 px-1 py-0.5 font-semibold text-purpleWarn">
                            谨防虚强
                          </span>
                        )}
                      </div>
                    )}
                  </button>
                );
              })}
            </div>
          )}

          {selectedSector && (
            <div className="mt-3 rounded-lg border border-optic/35 bg-rail/80 p-2.5">
              <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px]">
                <span className="font-bold text-ink1">
                  {activeSectorObj?.theme_name || sectorHistory?.theme_name || selectedSector} · 近 10 日竞价强度与开盘相对竞价溢价演变
                </span>
                <span className="text-[10px] text-ink2">
                  红线：09:25 竞价强度分（10~20） · 柱状：开盘后相对竞价溢价（金涨绿跌）
                </span>
              </div>
              {sectorHistoryLoading ? (
                <div className="py-8 text-center text-[11px] text-ink2">正在加载板块历史竞价走势...</div>
              ) : (
                <AuctionSectorTrendChart series={sectorHistory?.series ?? []} />
              )}
            </div>
          )}
        </div>

        <div className="flex flex-col gap-3 xl:col-span-4">
          <div className="rounded-lg border border-hairline bg-panel p-3">
            <div className="mb-2 flex items-center justify-between">
              <div className="flex items-center gap-1.5 text-xs font-bold text-ink1">
                <Lock className="h-3.5 w-3.5 text-gold" />
                <span>一字封死风向标</span>
              </div>
              <span className="font-mono-num text-[10.5px] text-ink2">
                {bellwethers.length} 只不可买观察
              </span>
            </div>
            {bellwethers.length === 0 ? (
              <div className="text-[11px] text-ink2">暂无一字涨停封死标的</div>
            ) : (
              <div className="flex flex-wrap gap-1.5">
                {bellwethers.slice(0, 8).map((b) => (
                  <button
                    key={b.symbol}
                    type="button"
                    onClick={() => onSelectStock(b.symbol)}
                    className="flex items-center gap-1.5 rounded border border-gold/40 bg-gold/10 px-2 py-1 text-[10.5px] hover:border-gold"
                  >
                    <span className="font-semibold text-ink1">{b.name}</span>
                    <span className="text-ink2">{b.sector_name}</span>
                    <span className="font-mono-num font-bold text-up">
                      {fmtPct(b.auc_pct_chg)}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-1">
            <div className="rounded-lg border border-down/35 bg-down/5 p-2.5">
              <div className="mb-1.5 flex items-center gap-1 text-[11px] font-bold text-down">
                <ShieldAlert className="h-3.5 w-3.5" />
                <span>竞价核按钮预警 ({nuclearWarnings.length})</span>
              </div>
              {nuclearWarnings.length === 0 ? (
                <div className="text-[10.5px] text-ink2">早盘暂无跌停级核单</div>
              ) : (
                <div className="space-y-1">
                  {nuclearWarnings.slice(0, 4).map((w) => (
                    <button
                      key={w.symbol}
                      type="button"
                      onClick={() => onSelectStock(w.symbol)}
                      className="flex w-full items-center justify-between rounded bg-panel/70 px-2 py-1 text-[10.5px] hover:bg-panel"
                    >
                      <span className="truncate font-semibold text-ink1">{w.name}</span>
                      <span className="font-mono-num text-down">{fmtPct(w.auc_pct_chg)}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="rounded-lg border border-purpleWarn/35 bg-purpleWarn/5 p-2.5">
              <div className="mb-1.5 flex items-center gap-1 text-[11px] font-bold text-purpleWarn">
                <TrendingUp className="h-3.5 w-3.5" />
                <span>一致高开防坑 ({overheatWarnings.length})</span>
              </div>
              {overheatWarnings.length === 0 ? (
                <div className="text-[10.5px] text-ink2">暂无过度一致性高开</div>
              ) : (
                <div className="space-y-1">
                  {overheatWarnings.slice(0, 4).map((w) => (
                    <button
                      key={w.symbol}
                      type="button"
                      onClick={() => onSelectStock(w.symbol)}
                      className="flex w-full items-center justify-between rounded bg-panel/70 px-2 py-1 text-[10.5px] hover:bg-panel"
                    >
                      <span className="truncate font-semibold text-ink1">{w.name}</span>
                      <span className="font-mono-num text-up">{fmtPct(w.auc_pct_chg)}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

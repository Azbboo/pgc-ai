"use client";

import { Flame, Lock, ShieldAlert, TrendingUp } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type {
  AuctionCandidateItem,
  AuctionSectorBoardItem,
  AuctionWarningItem,
} from "@/types/callAuction";

interface AuctionSectorBoardProps {
  sectors: AuctionSectorBoardItem[];
  nuclearWarnings: AuctionWarningItem[];
  overheatWarnings: AuctionWarningItem[];
  bellwethers: AuctionCandidateItem[];
  onSelectStock: (symbol: string) => void;
}

export function AuctionSectorBoard({
  sectors,
  nuclearWarnings,
  overheatWarnings,
  bellwethers,
  onSelectStock,
}: AuctionSectorBoardProps) {
  return (
    <div className="grid grid-cols-1 gap-3 xl:grid-cols-12">
      <div className="rounded-lg border border-hairline bg-panel p-3 xl:col-span-7">
        <div className="mb-2 flex items-center justify-between">
          <div className="flex items-center gap-1.5 text-xs font-bold text-ink1">
            <Flame className="h-3.5 w-3.5 text-up" />
            <span>09:25 主线题材强度榜（10~20 分）</span>
          </div>
          <span className="font-mono-num text-[10.5px] text-ink2">
            共 {sectors.length} 个活跃方向
          </span>
        </div>

        {sectors.length === 0 ? (
          <div className="rounded border border-dashed border-hairline px-3 py-6 text-center text-[11px] text-ink2">
            当前暂无满足口径的主线题材竞价切片
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {sectors.slice(0, 9).map((sec) => {
              const netWan = Number.isFinite(sec.auc_net) ? sec.auc_net / 1e4 : 0;
              const strongTone =
                sec.sector_score >= 16
                  ? "border-up/45 bg-up/8"
                  : sec.sector_score >= 13
                  ? "border-gold/40 bg-gold/5"
                  : "border-hairline bg-subtle/40";
              return (
                <div
                  key={sec.theme_code}
                  className={`rounded border px-2.5 py-2 text-[11px] transition-colors ${strongTone}`}
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="truncate font-bold text-ink1">{sec.theme_name}</span>
                    <span className="font-mono-num shrink-0 rounded bg-panel px-1.5 py-0.5 text-[10px] font-bold text-up">
                      {sec.sector_score}分
                    </span>
                  </div>
                  <div className="font-mono-num mt-1.5 flex items-center justify-between text-[10px] text-ink2">
                    <span>
                      抢筹 <b className="text-ink1">{sec.strong_cnt}</b>/{sec.stock_count} 家
                    </span>
                    <span className={netWan >= 0 ? "text-up" : "text-down"}>
                      净额 {netWan >= 0 ? "+" : ""}
                      {netWan.toFixed(0)}万
                    </span>
                  </div>
                  {(sec.is_emerging_small || sec.is_fake_strong) && (
                    <div className="mt-1 flex items-center gap-1 text-[9.5px]">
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
                </div>
              );
            })}
          </div>
        )}
      </div>

      <div className="flex flex-col gap-3 xl:col-span-5">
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

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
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
  );
}

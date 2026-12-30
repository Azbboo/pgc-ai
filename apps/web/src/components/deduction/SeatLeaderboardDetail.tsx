"use client";

import { useQuery } from "@tanstack/react-query";
import { Crosshair, LineChart, LoaderCircle } from "lucide-react";
import { FollowToggleButton } from "@/components/shared/FollowToggleButton";
import { fmtPct } from "@/lib/formatters";
import { reviewApi } from "@/lib/reviewApi";
import { validTicker } from "@/lib/routes";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import { useTerminalStore } from "@/stores/useTerminalStore";

function fmtWan(wan: number): string {
  if (!Number.isFinite(wan)) return "--";
  const abs = Math.abs(wan);
  const sign = wan > 0 ? "+" : wan < 0 ? "-" : "";
  if (abs >= 10000) return `${sign}${(abs / 10000).toFixed(2)}亿`;
  return `${sign}${Math.round(abs)}万`;
}

export function SeatLeaderboardDetail({
  selectedKey,
  days,
  verifiedOnly,
  sopPicks = [],
  riskReady = true,
  riskReason = "",
  blockedSymbols,
  inspectStock,
  onSelectStock,
  onAddToPlan,
  onTactical,
  pendingSymbol,
}: {
  selectedKey: string;
  days: number;
  verifiedOnly: boolean;
  sopPicks?: string[];
  riskReady?: boolean;
  riskReason?: string;
  blockedSymbols?: ReadonlySet<string>;
  inspectStock: (symbol: string, ctx?: QuickViewQueueContext) => void;
  onSelectStock: (symbol: string) => void;
  onAddToPlan?: (symbol: string, name: string) => void;
  onTactical?: (symbol: string) => void;
  pendingSymbol?: string;
}) {
  const openSeatDossier = useTerminalStore((s) => s.openSeatDossier);
  const { data: detail, isLoading: loadingDetail, isError } = useQuery({
    queryKey: ["review", "seat", selectedKey, days, verifiedOnly],
    queryFn: () => reviewApi.seatDossier(selectedKey, "", days, verifiedOnly),
    enabled: !!selectedKey,
    staleTime: 30_000,
    retry: false,
  });

  return (
    <div className="flex min-h-0 flex-col gap-2.5 overflow-y-auto p-3 lg:col-span-7">
      {!riskReady && (
        <div role="status" className="rounded-subtle border border-gold/40 bg-gold/10 px-2.5 py-1.5 text-[11px] font-medium text-ink1">
          {riskReason || "当日风险清单暂未就绪，已暂停加入计划与战术推演。"}
        </div>
      )}
      {loadingDetail && !detail ? (
        <div className="py-12 text-center text-ink2">正在读取席位交易记录…</div>
      ) : !detail ? (
        <div className="py-12 text-center text-ink2">
          {isError ? "席位档案暂时无法读取" : "选择游资或营业部查看交易记录"}
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2">
            <div>
              <div className="flex items-center gap-2">
                <span className="text-sm font-extrabold text-ink1">{detail.trader_name}</span>
                <span className="rounded border border-optic/40 bg-optic/15 px-1.5 py-0.5 text-[10px] font-bold text-optic">
                  {detail.style_tag}
                </span>
              </div>
              <p className="mt-0.5 text-[11px] text-ink2">{detail.style_verdict}</p>
            </div>
            <div className="flex shrink-0 items-center gap-1.5">
              <FollowToggleButton
                targetType="SEAT"
                targetKey={selectedKey || detail.trader_name}
                targetName={detail.trader_name}
                size="xs"
                followedLabel="已关注"
                unfollowedLabel="关注席位"
              />
              <button
                type="button"
                onClick={() => openSeatDossier(detail.trader_name)}
                className="rounded border border-gold/45 bg-gold/10 px-2 py-1 text-[11px] font-semibold text-gold hover:bg-gold/20"
              >
                弹出完整档案
              </button>
            </div>
          </div>

          {/* Metrics Grid */}
          <div className="font-mono-num grid grid-cols-2 gap-2 sm:grid-cols-5">
            <div className="rounded bg-subtle px-2 py-1.5">
              <div className="text-[11px] text-ink2">次日胜率</div>
              <div className="font-bold text-ink1">
                {detail.stats.next_win_rate_pct !== null
                  ? fmtPct(detail.stats.next_win_rate_pct, 0, false)
                  : "待验"}
              </div>
            </div>
            <div className="rounded bg-subtle px-2 py-1.5">
              <div className="text-[11px] text-ink2">次日开盘</div>
              <div className={(detail.stats.next_open_avg_pct ?? 0) >= 0 ? "font-bold text-up" : "font-bold text-down"}>
                {detail.stats.next_open_avg_pct !== null ? fmtPct(detail.stats.next_open_avg_pct) : "--"}
              </div>
            </div>
            <div className="rounded bg-subtle px-2 py-1.5">
              <div className="text-[11px] text-ink2">次日均收</div>
              <div className={(detail.stats.next_close_avg_pct ?? 0) >= 0 ? "font-bold text-up" : "font-bold text-down"}>
                {detail.stats.next_close_avg_pct !== null ? fmtPct(detail.stats.next_close_avg_pct) : "--"}
              </div>
            </div>
            <div className="rounded bg-subtle px-2 py-1.5">
              <div className="text-[11px] text-ink2">3日均益</div>
              <div className={(detail.stats.t3_close_avg_pct ?? 0) >= 0 ? "font-bold text-up" : "font-bold text-down"}>
                {detail.stats.t3_close_avg_pct != null ? fmtPct(detail.stats.t3_close_avg_pct) : "--"}
              </div>
            </div>
            <div className="rounded bg-subtle px-2 py-1.5">
              <div className="text-[11px] text-ink2">大面率</div>
              <div className="font-bold text-purpleWarn">
                {detail.stats.noodle_rate_pct != null ? fmtPct(detail.stats.noodle_rate_pct, 0, false) : "--"}
              </div>
            </div>
          </div>

          {detail.branches && detail.branches.length > 0 && (
            <div className="font-mono-num flex flex-wrap gap-1 text-[10px]">
              {detail.branches.map((br) => (
                <span
                  key={br.seat_name}
                  className="rounded border border-hairline bg-subtle/60 px-1.5 py-0.5 text-ink2"
                >
                  {br.seat_name} ({br.count}次)
                </span>
              ))}
            </div>
          )}

          <div className="min-h-0 flex-1 space-y-1.5 overflow-y-auto pr-1">
            {detail.recent_trades.map((tr, idx) => {
              const inPlan = sopPicks.includes(tr.symbol);
              const hardBlocked = Boolean(blockedSymbols?.has(tr.symbol.toUpperCase()));
              const canWrite = riskReady && !hardBlocked;
              const blockTitle = !riskReady ? (riskReason || "风险清单暂不可用") : hardBlocked ? "触发当日硬风控拦截" : undefined;
              return (
                <div
                  key={`${tr.trade_date}-${tr.symbol}-${idx}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded border border-hairline/70 bg-subtle/40 px-2.5 py-1.5"
                >
                  <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                    <span className="font-mono-num text-[10px] text-ink2">{tr.trade_date.slice(5)}</span>
                    <span
                      className={`rounded px-1 py-0.5 text-[11px] font-bold ${
                        tr.side === "BUY" ? "bg-up/15 text-up" : "bg-down/15 text-down"
                      }`}
                    >
                      {tr.side === "BUY" ? "买" : "卖"}
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        inspectStock(tr.symbol, {
                          title: `${detail.trader_name} 近期上榜标的`,
                          items: detail.recent_trades.map((x) => ({
                            symbol: x.symbol,
                            name: x.name,
                            tag: `${x.trade_date.slice(5)} ${x.side === "BUY" ? "买" : "卖"}`,
                          })),
                        })
                      }
                      title="点击原地查看个股K线与情报详情"
                      className="inline-flex items-center gap-1 font-bold text-ink1 hover:text-optic hover:underline"
                    >
                      {tr.name}
                      <LineChart className="h-3 w-3 text-optic" />
                    </button>
                    <span className="rounded bg-subtle px-1 text-[11px] text-ink2">{tr.auth_label}</span>
                    <button type="button" className="text-ink2 hover:text-ink1" onClick={() => onSelectStock(tr.symbol)}>
                      看盘
                    </button>
                  </div>
                  <div className="flex flex-wrap items-center gap-2 text-[11px]">
                    <span className={`font-mono-num ${tr.net_wan >= 0 ? "font-bold text-up" : "font-bold text-down"}`}>
                      {fmtWan(tr.net_wan)}
                    </span>
                    {tr.next_close_pct !== null && (
                      <span className={`font-mono-num ${tr.next_close_pct >= 0 ? "text-up" : "text-down"}`}>
                        次日 {fmtPct(tr.next_close_pct)}
                      </span>
                    )}
                    {tr.t3_close_pct != null && (
                      <span className={`font-mono-num ${tr.t3_close_pct >= 0 ? "text-up" : "text-down"}`}>
                        三日 {fmtPct(tr.t3_close_pct)}
                      </span>
                    )}
                    {canWrite && onTactical && validTicker(tr.symbol, "CN_A") && (
                      <button
                        type="button"
                        disabled={pendingSymbol === tr.symbol}
                        onClick={() => onTactical(tr.symbol)}
                        title="核对当日不复权价格后进入战术推演"
                        className="inline-flex items-center gap-0.5 rounded border border-hairline bg-panel px-1.5 py-0.5 text-[10px] font-semibold text-ink1 hover:border-optic hover:text-optic"
                      >
                        {pendingSymbol === tr.symbol ? (
                          <LoaderCircle className="h-2.5 w-2.5 motion-safe:animate-spin" />
                        ) : (
                          <Crosshair className="h-2.5 w-2.5" />
                        )}
                        推演
                      </button>
                    )}
                    {onAddToPlan && (
                      <button
                        type="button"
                        disabled={!canWrite}
                        title={blockTitle}
                        onClick={() => canWrite && onAddToPlan(tr.symbol, tr.name)}
                        className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold disabled:cursor-not-allowed disabled:opacity-50 ${
                          inPlan
                            ? "border-gold/50 bg-gold/15 text-gold"
                            : "border-hairline bg-panel text-optic enabled:hover:border-optic"
                        }`}
                      >
                        {inPlan ? "已加" : "+计划"}
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}

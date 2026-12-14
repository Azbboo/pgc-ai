"use client";

import { useEffect, useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import {
  AlertTriangle,
  Award,
  Flame,
  LineChart,
  ShieldCheck,
  TrendingDown,
  TrendingUp,
  X,
} from "lucide-react";
import { FollowToggleButton } from "@/components/shared/FollowToggleButton";
import { PanelCardSkeleton, TableRowsSkeleton } from "@/components/shared/SkeletonLoader";
import { reviewApi } from "@/lib/reviewApi";
import { fmtPct } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { SeatDossierPayload, SingleTraderHoldingsPayload } from "@/types/terminal";

function fmtWan(wan: number): string {
  const abs = Math.abs(wan);
  const sign = wan > 0 ? "+" : wan < 0 ? "-" : "";
  if (abs >= 10000) return `${sign}${(abs / 10000).toFixed(2)}亿`;
  return `${sign}${Math.round(abs)}万`;
}

function styleBadgeClass(tone: SeatDossierPayload["style_tone"]): string {
  if (tone === "up") return "border-up/55 bg-up/15 text-up";
  if (tone === "gold") return "border-gold/55 bg-gold/15 text-gold";
  if (tone === "down") return "border-down/55 bg-down/15 text-down";
  if (tone === "purple") return "border-purpleWarn/55 bg-purpleWarn/15 text-purpleWarn";
  return "border-optic/55 bg-optic/15 text-optic";
}

function authPillClass(grade: string): string {
  if (grade === "HIGH") return "bg-optic/15 text-optic border-optic/40";
  if (grade === "LASA") return "bg-down/15 text-down border-down/40";
  if (grade === "SPOOF_RISK") return "bg-purpleWarn/15 text-purpleWarn border-purpleWarn/45";
  return "bg-gold/15 text-gold border-gold/40";
}

/**
 * Hot-Money Seat Dossier Drawer (游资大佬历史战绩档案):
 * Shows real multi-day LHB appearances, authenticity hit rate, next-day open/close premium & win rate,
 * preferred sectors, and clickable recent trades that launch right into Quick-View queue scanning!
 */
export function SeatDossierModal() {
  const trader = useTerminalStore((s) => s.seatDossierTrader);
  const close = useTerminalStore((s) => s.closeSeatDossier);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const rollingDays = useTerminalStore((s) => s.rollingDays);
  const dayIdx = useTerminalStore((s) => s.dayIdx);

  const [data, setData] = useState<SeatDossierPayload | null>(null);
  const [holdings, setHoldings] = useState<SingleTraderHoldingsPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [windowDays, setWindowDays] = useState<10 | 30 | 60>(30);

  const tradeDate = rollingDays[dayIdx]?.iso || undefined;

  useEffect(() => {
    if (!trader) {
      setData(null);
      setHoldings(null);
      return;
    }
    let alive = true;
    setLoading(true);
    Promise.all([
      reviewApi.seatDossier(trader, tradeDate, windowDays, false),
      reviewApi.singleTraderHoldings(trader, Math.min(30, Math.max(10, windowDays)), "calibrated", true).catch(() => null),
    ])
      .then(([res, holdRes]) => {
        if (alive) {
          setData(res);
          setHoldings(holdRes);
        }
      })
      .catch(() => {
        if (alive) {
          setData(null);
          setHoldings(null);
        }
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [trader, tradeDate, windowDays]);

  if (!trader) return null;

  const st = data?.stats;
  const tradeQueue = {
    title: `${trader} 近期龙虎战绩`,
    items: (data?.recent_trades ?? []).map((t) => ({
      symbol: t.symbol,
      name: t.name,
      tag: `${t.trade_date.slice(5)} ${t.side === "BUY" ? "买" : "卖"} ${fmtWan(t.net_wan)}`,
    })),
  };

  return (
    <Dialog.Root
      open={Boolean(trader)}
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/65 backdrop-blur-sm" />
        <Dialog.Content
          aria-describedby={undefined}
          className="glass-surface pgc-pop-in fixed right-0 top-0 z-50 flex h-full w-[min(600px,96vw)] flex-col overflow-hidden border-l border-line-strong shadow-2xl outline-none"
        >
          {/* Header */}
          <div className="flex items-start justify-between gap-3 border-b border-hairline bg-panel px-4 py-3">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-gold/40 bg-gold/15 text-gold">
                  <Award className="h-4 w-4" />
                </span>
                <Dialog.Title className="truncate text-base font-extrabold text-ink1">
                  {trader} · 游资战绩档案
                </Dialog.Title>
                {data && (
                  <span
                    className={`rounded-md border px-2 py-0.5 text-[10.5px] font-bold ${styleBadgeClass(
                      data.style_tone
                    )}`}
                  >
                    {data.style_tag}
                  </span>
                )}
              </div>
              <p className="mt-1 text-[11px] text-ink2">
                {data?.profile_hint || "基于近期真实龙虎榜与次日开盘/收盘行情自动回溯统计"}
              </p>
            </div>
            <div className="flex shrink-0 items-center gap-1.5">
              <FollowToggleButton
                targetType="SEAT"
                targetKey={trader}
                targetName={trader}
                size="xs"
                followedLabel="已关注"
                unfollowedLabel="关注席位"
              />
              <div className="flex items-center rounded border border-hairline bg-subtle p-0.5 text-[10px]">
                {([10, 30, 60] as const).map((d) => (
                  <button
                    key={d}
                    type="button"
                    onClick={() => setWindowDays(d)}
                    className={`rounded px-1.5 py-0.5 font-semibold ${
                      windowDays === d ? "bg-panel text-optic" : "text-ink2 hover:text-ink1"
                    }`}
                  >
                    {d}日
                  </button>
                ))}
              </div>
              <button
                type="button"
                onClick={close}
                className="rounded-md border border-hairline p-1.5 text-ink2 hover:bg-subtle hover:text-ink1"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          {/* Body */}
          <div className="min-h-0 flex-1 space-y-3.5 overflow-y-auto p-4 text-xs">
            {loading && !data ? (
              <div className="space-y-3 py-2">
                <PanelCardSkeleton
                  cards={3}
                  label={`正在回溯「${trader}」近 12 个交易日真实龙虎席位与次日溢价`}
                />
                <TableRowsSkeleton rows={5} cols={4} compact />
              </div>
            ) : !data ? (
              <div className="rounded-xl border border-dashed border-hairline py-12 text-center text-ink2">
                暂未能读取该席位历史档案，请稍后再试
              </div>
            ) : (
              <>
                {/* Verdict Banner */}
                <div className="rounded-xl border border-optic/30 bg-optic/5 p-3">
                  <div className="flex items-start gap-2">
                    <Flame className="mt-0.5 h-4 w-4 shrink-0 text-up" />
                    <div className="space-y-1">
                      <div className="text-[11.5px] font-semibold leading-relaxed text-ink1">
                        {data.style_verdict}
                      </div>
                      {data.shared_branch_risk && (
                        <div className="flex items-center gap-1 text-[10.5px] text-gold">
                          <AlertTriangle className="h-3 w-3 shrink-0" />
                          提示：该席位所属营业部存在多路资金/量化混居可能，单笔小额或双边对倒时勿轻信为本人重仓。
                        </div>
                      )}
                    </div>
                  </div>
                </div>

                {/* 4 Core KPI Tiles */}
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                  <div className="panel-card p-2.5">
                    <div className="text-[10px] text-ink2">近 {data.scan_days} 日上榜 / 真席</div>
                    <div className="font-mono-num mt-1 text-base font-extrabold text-ink1">
                      {st?.total_appearances ?? 0}次
                    </div>
                    <div className="font-mono-num mt-0.5 text-[10px] text-optic">
                      真席占比 {(st?.high_conf_ratio_pct ?? 0).toFixed(0)}%
                    </div>
                  </div>

                  <div className="panel-card p-2.5">
                    <div className="text-[10px] text-ink2">次日平均开盘溢价</div>
                    <div
                      className={`font-mono-num mt-1 text-base font-extrabold ${
                        (st?.next_open_avg_pct ?? 0) >= 0 ? "text-up" : "text-down"
                      }`}
                    >
                      {st?.next_open_avg_pct !== null && st?.next_open_avg_pct !== undefined
                        ? fmtPct(st.next_open_avg_pct)
                        : "待验证"}
                    </div>
                    <div className="font-mono-num mt-0.5 text-[10px] text-ink2">
                      已跟踪 {st?.tracked_next_count ?? 0} 笔买单
                    </div>
                  </div>

                  <div className="panel-card p-2.5">
                    <div className="text-[10px] text-ink2">次日收盘真实胜率</div>
                    <div
                      className={`font-mono-num mt-1 text-base font-extrabold ${
                        (st?.next_win_rate_pct ?? 0) >= 55
                          ? "text-up"
                          : (st?.next_win_rate_pct ?? 0) >= 40
                          ? "text-gold"
                          : "text-down"
                      }`}
                    >
                      {st?.next_win_rate_pct !== null && st?.next_win_rate_pct !== undefined
                        ? `${st.next_win_rate_pct.toFixed(0)}%`
                        : "待验证"}
                    </div>
                    <div className="font-mono-num mt-0.5 text-[10px] text-ink2">
                      均收{" "}
                      {st?.next_close_avg_pct !== null && st?.next_close_avg_pct !== undefined
                        ? fmtPct(st.next_close_avg_pct)
                        : "—"}{" "}
                      · 3日{" "}
                      {st?.t3_close_avg_pct !== null && st?.t3_close_avg_pct !== undefined
                        ? fmtPct(st.t3_close_avg_pct)
                        : "—"}
                    </div>
                  </div>

                  <div className="panel-card p-2.5">
                    <div className="text-[10px] text-ink2">均笔买额 / 大面率</div>
                    <div className="font-mono-num mt-1 text-base font-extrabold text-gold">
                      {Math.round(st?.avg_buy_wan ?? 0)}万
                    </div>
                    <div className="font-mono-num mt-0.5 text-[10px] text-purpleWarn">
                      大面率{" "}
                      {st?.noodle_rate_pct !== null && st?.noodle_rate_pct !== undefined
                        ? `${st.noodle_rate_pct.toFixed(0)}%`
                        : "—"}
                    </div>
                  </div>
                </div>

                {/* Preferred Sectors */}
                {data.preferred_industries.length > 0 && (
                  <div className="panel-card p-3">
                    <div className="mb-2 text-[11px] font-bold text-ink1">近期主攻板块偏好</div>
                    <div className="flex flex-wrap gap-1.5">
                      {data.preferred_industries.map((ind) => (
                        <span
                          key={ind.industry}
                          className="inline-flex items-center gap-1.5 rounded-md border border-hairline bg-subtle px-2 py-1 text-[11px]"
                        >
                          <span className="font-semibold text-ink1">{ind.industry}</span>
                          <span className="font-mono-num text-[10px] text-ink2">{ind.count}次</span>
                          <span
                            className={`font-mono-num text-[10px] font-bold ${
                              ind.net_wan >= 0 ? "text-up" : "text-down"
                            }`}
                          >
                            {fmtWan(ind.net_wan)}
                          </span>
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                {/* Estimated Current Held Stocks */}
                {holdings && holdings.positions.length > 0 && (
                  <div className="panel-card space-y-2 p-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[11px] font-bold text-ink1">
                        当前推算持仓股（近 {holdings.days} 日买卖口径）
                      </span>
                      <span className="font-mono-num text-[11px] font-bold text-up">
                        合计{" "}
                        {holdings.est_holding_yi >= 1
                          ? `${holdings.est_holding_yi.toFixed(2)}亿`
                          : `${Math.round(holdings.est_holding_yi * 10000)}万`}
                      </span>
                    </div>
                    <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                      {holdings.positions.slice(0, 6).map((pos) => (
                        <button
                          key={pos.symbol}
                          type="button"
                          onClick={() => {
                            close();
                            selectStock(pos.symbol, true, {
                              title: `${trader} 当前持仓股`,
                              items: holdings.positions.map((x) => ({
                                symbol: x.symbol,
                                name: x.stock_name,
                              })),
                            });
                          }}
                          className="flex items-center justify-between gap-2 rounded-lg border border-hairline bg-subtle/60 px-2.5 py-1.5 text-left hover:border-optic"
                        >
                          <div className="min-w-0">
                            <div className="truncate font-bold text-ink1">{pos.stock_name}</div>
                            <div className="font-mono-num text-[9.5px] text-ink2">
                              {pos.last_buy_date.slice(5)} · {pos.status_label}
                            </div>
                          </div>
                          <div className="font-mono-num shrink-0 text-right">
                            <div className="text-[11px] font-bold text-up">
                              {pos.est_holding_yi >= 1
                                ? `${pos.est_holding_yi.toFixed(2)}亿`
                                : `${Math.round(pos.est_holding_yi * 10000)}万`}
                            </div>
                            <div
                              className={`text-[10px] ${
                                pos.unrealized_pct >= 0 ? "text-up" : "text-down"
                              }`}
                            >
                              {fmtPct(pos.unrealized_pct)}
                            </div>
                          </div>
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {/* Recent Trades with Real Next-Day Follow-Through */}
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-[11.5px] font-bold text-ink1">
                      近期真实上榜与次日兑现明细（点标的连翻看图）
                    </span>
                    <span className="font-mono-num text-[10px] text-ink2">
                      共 {data.recent_trades.length} 笔
                    </span>
                  </div>

                  {data.recent_trades.length === 0 ? (
                    <div className="rounded-lg border border-dashed border-hairline py-8 text-center text-ink2">
                      近期暂无该席位上榜记录
                    </div>
                  ) : (
                    <div className="divide-y divide-hairline overflow-hidden rounded-xl border border-hairline bg-panel">
                      {data.recent_trades.map((tr, i) => (
                        <div
                          key={`${tr.trade_date}-${tr.symbol}-${i}`}
                          onContextMenu={(e) => {
                            e.preventDefault();
                            openStockContextMenu({
                              x: e.clientX,
                              y: e.clientY,
                              symbol: tr.symbol,
                              name: tr.name,
                            });
                          }}
                          className="space-y-1.5 p-2.5 transition-colors hover:bg-subtle/45"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                              <span className="font-mono-num text-[10.5px] text-ink2">
                                {tr.trade_date.slice(5)}
                              </span>
                              <span
                                className={`rounded px-1 py-0.5 text-[9.5px] font-bold ${
                                  tr.side === "BUY"
                                    ? "bg-up/15 text-up"
                                    : "bg-down/15 text-down"
                                }`}
                              >
                                {tr.side === "BUY" ? "主买" : "主卖"}
                              </span>
                              <button
                                type="button"
                                onClick={() => {
                                  close();
                                  selectStock(tr.symbol, true, tradeQueue);
                                }}
                                className="flex items-center gap-1 font-bold text-ink1 hover:text-optic"
                              >
                                {tr.name}
                                <LineChart className="h-3 w-3 text-optic/80" />
                              </button>
                              <span className="font-mono-num text-[10px] text-ink2">{tr.code}</span>
                              <span
                                className={`inline-flex items-center gap-0.5 rounded border px-1 py-0.5 text-[9.5px] font-semibold ${authPillClass(
                                  tr.auth_grade
                                )}`}
                              >
                                {tr.auth_grade === "HIGH" && <ShieldCheck className="h-2.5 w-2.5" />}
                                {tr.auth_label}
                              </span>
                            </div>

                            <span
                              className={`font-mono-num text-xs font-bold ${
                                tr.net_wan >= 0 ? "text-up" : "text-down"
                              }`}
                            >
                              {fmtWan(tr.net_wan)}
                            </span>
                          </div>

                          <div className="font-mono-num flex flex-wrap items-center justify-between gap-2 text-[10.5px]">
                            <span className="truncate font-sans text-[10px] text-ink2">
                              {tr.industry} · {tr.seat_name}
                            </span>

                            <div className="flex shrink-0 items-center gap-2">
                              {tr.next_open_pct !== null && (
                                <span className="text-ink2">
                                  次开{" "}
                                  <b className={tr.next_open_pct >= 0 ? "text-up" : "text-down"}>
                                    {fmtPct(tr.next_open_pct)}
                                  </b>
                                </span>
                              )}
                              {tr.next_close_pct !== null && (
                                <span className="flex items-center gap-0.5">
                                  {tr.next_close_pct >= 0 ? (
                                    <TrendingUp className="h-3 w-3 text-up" />
                                  ) : (
                                    <TrendingDown className="h-3 w-3 text-down" />
                                  )}
                                  <b className={tr.next_close_pct >= 0 ? "text-up" : "text-down"}>
                                    {fmtPct(tr.next_close_pct)}
                                  </b>
                                </span>
                              )}
                              {tr.t3_close_pct !== null && tr.t3_close_pct !== undefined && (
                                <span className="text-ink2">
                                  3日{" "}
                                  <b className={tr.t3_close_pct >= 0 ? "text-up" : "text-down"}>
                                    {fmtPct(tr.t3_close_pct)}
                                  </b>
                                </span>
                              )}
                              <span className="font-sans rounded bg-subtle px-1.5 py-0.5 text-[9.5px] text-ink2">
                                {tr.next_verdict}
                              </span>
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </>
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

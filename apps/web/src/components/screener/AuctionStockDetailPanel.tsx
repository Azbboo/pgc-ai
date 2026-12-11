"use client";

import { Activity, CalendarRange, ShieldCheck } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { AuctionCandidateItem, AuctionStockHistoryPayload } from "@/types/callAuction";
import { AuctionIntradayTickChart, AuctionMultiDayHistoryChart } from "./AuctionCharts";

interface AuctionStockDetailPanelProps {
  item: AuctionCandidateItem;
  history: AuctionStockHistoryPayload | null;
  trace: Record<string, unknown> | null;
  loading: boolean;
}

function patternToneCls(tone?: string): string {
  if (tone === "up") return "border-up/40 bg-up/15 text-up";
  if (tone === "down") return "border-down/40 bg-down/15 text-down";
  if (tone === "gold") return "border-gold/40 bg-gold/15 text-gold";
  return "border-hairline bg-subtle text-ink2";
}

export function AuctionStockDetailPanel({
  item,
  history,
  trace,
  loading,
}: AuctionStockDetailPanelProps) {
  const brief = item.brief || {};
  const series = history?.daily_series ?? [];
  const validAfter = series.filter((d) => d.after_auc_pct !== null);
  const avgAuc =
    series.length > 0
      ? series.reduce((acc, d) => acc + d.auc_pct_chg, 0) / series.length
      : null;
  const avgAfter =
    validAfter.length > 0
      ? validAfter.reduce((acc, d) => acc + Number(d.after_auc_pct ?? 0), 0) / validAfter.length
      : null;

  return (
    <div className="space-y-3 border-t border-hairline bg-app/70 p-3 text-[11px]">
      {loading && !history ? (
        <div className="py-8 text-center text-ink2">正在加载 09:15–09:25 竞价分时与近 10 日历史轨迹...</div>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            <div className="rounded-lg border border-hairline bg-panel p-2.5">
              <div className="mb-1.5 flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex items-center gap-1.5 font-semibold text-ink1">
                  <Activity className="h-3.5 w-3.5 text-optic" />
                  <span>09:15–09:25 竞价分时轨迹（撮合涨幅 + 红买/绿卖未匹配量）</span>
                </div>
                {history?.pattern_tag && (
                  <span
                    className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${patternToneCls(
                      history.pattern_tone,
                    )}`}
                  >
                    {history.pattern_tag}
                  </span>
                )}
              </div>

              <AuctionIntradayTickChart ticks={history?.ticks ?? []} />

              {history?.seal_timeline && history.seal_timeline.length > 0 && (
                <div className="font-mono-num mt-2 flex flex-wrap items-center gap-1.5 border-t border-hairline/70 pt-1.5 text-[10px] text-ink2">
                  <span className="font-sans font-semibold text-gold">封单演变：</span>
                  {history.seal_timeline.map((sf) => (
                    <span key={sf.time} className="rounded bg-subtle px-1.5 py-0.5 text-ink1">
                      {sf.time} <b>{sf.seal_wan.toFixed(0)}万</b>
                    </span>
                  ))}
                </div>
              )}
            </div>

            <div className="rounded-lg border border-hairline bg-panel p-2.5">
              <div className="mb-1.5 flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex items-center gap-1.5 font-semibold text-ink1">
                  <CalendarRange className="h-3.5 w-3.5 text-gold" />
                  <span>近 {series.length || 10} 日历史竞价与相对竞价兑现走势</span>
                </div>
                {avgAuc !== null && (
                  <div className="font-mono-num flex items-center gap-2 text-[10px] text-ink2">
                    <span>
                      均竞价{" "}
                      <b className={avgAuc >= 0 ? "text-up" : "text-down"}>{fmtPct(avgAuc)}</b>
                    </span>
                    {avgAfter !== null && (
                      <span>
                        均开收{" "}
                        <b className={avgAfter >= 0 ? "text-up" : "text-down"}>
                          {fmtPct(avgAfter)}
                        </b>
                      </span>
                    )}
                  </div>
                )}
              </div>

              <AuctionMultiDayHistoryChart series={series} />
            </div>
          </div>

          <div className="rounded-lg border border-hairline bg-panel px-3 py-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 font-semibold text-ink1">
                <ShieldCheck className="h-3.5 w-3.5 text-optic" />
                <span>
                  八维盘口拆解（竞价净额 {item.auc_net_wan.toFixed(0)} 万 · 板块第 {item.peer_rank} 名 · 竞价量比{" "}
                  {item.auc_vol_ratio.toFixed(1)} 倍）
                </span>
              </div>
              <div className="font-mono-num flex flex-wrap items-center gap-3 text-[10.5px] text-ink2">
                <span>十日涨幅：{String(brief.ret_10d ?? "--")}%</span>
                <span>昨日连板：{String(brief.prev_boards ?? 0)} 板</span>
                <span>流通市值：{String(brief.circ_mv_yi ?? "--")} 亿</span>
                <span>风控扣分：{Number(item.k3_risk ?? 0).toFixed(0)}</span>
              </div>
            </div>
            {trace && typeof trace.rationale === "string" && trace.rationale && (
              <div className="mt-1.5 rounded bg-subtle/60 px-2.5 py-1.5 text-ink1">
                {trace.rationale}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}

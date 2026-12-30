"use client";

import { Activity, CalendarRange, ShieldCheck } from "lucide-react";
import { AuctionTacticalLaunch } from "@/components/workstation/TacticalLaunch";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { AuctionCandidateItem, AuctionStockHistoryPayload } from "@/types/callAuction";
import { AuctionIntradayTickChart, AuctionMultiDayHistoryChart } from "./AuctionCharts";
import { AuctionTailBadge } from "./AuctionTailBadge";
import { isV6MainPoolCandidate } from "./auctionPresentation";
import { auctionDisplayText, formatTailDetailLine, TAIL_BLOCK_NOTE } from "./auctionTableHelpers";

interface AuctionStockDetailPanelProps {
  item: AuctionCandidateItem;
  history: AuctionStockHistoryPayload | null;
  trace: Record<string, unknown> | null;
  loading: boolean;
  historical: boolean;
  canLaunchTactical?: boolean;
  onBeforeTactical?: (item: AuctionCandidateItem) => boolean;
}

function patternToneCls(tone?: string): string {
  if (tone === "up") return "border-up/40 bg-up/15 text-up";
  if (tone === "down") return "border-down/40 bg-down/15 text-down";
  if (tone === "gold") return "border-gold/40 bg-gold/15 text-gold";
  return "border-hairline bg-subtle text-ink2";
}

function TailTrajectory({ item, line }: {
  item: AuctionCandidateItem;
  line: NonNullable<ReturnType<typeof formatTailDetailLine>>;
}) {
  return (
    <div
      aria-label="竞价尾段特征"
      role="group"
      className="font-mono-num tabular-nums mt-2 flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 border-t border-hairline pt-1.5 text-[10px] text-ink2 lg:col-span-2"
    >
      <span className="inline-flex items-center gap-1 whitespace-nowrap font-sans font-semibold text-ink1 max-lg:order-first">
        尾段特征
        {item.tail_pattern === "STEADY" ? (
          <span className="rounded border border-hairline bg-subtle/50 px-1 py-0.5 font-normal text-ink2">尾段平稳</span>
        ) : (
          <AuctionTailBadge item={item} />
        )}
      </span>
      {line.summary && <span className="min-w-0 break-words text-ink1 max-lg:w-full">{line.summary}</span>}
      {line.last60 && <span className="whitespace-nowrap">尾60秒 {line.last60}</span>}
      {line.drop && <span className="whitespace-nowrap">高点回落 {line.drop}</span>}
      {line.openBid && <span className="whitespace-nowrap">尾盘变动 {line.openBid}</span>}
      {item.tail_hard_block && <span className="whitespace-nowrap font-sans text-gold max-lg:order-first max-lg:ml-auto">{TAIL_BLOCK_NOTE}</span>}
    </div>
  );
}

export function AuctionStockDetailPanel({
  item, history, trace, loading, historical, canLaunchTactical, onBeforeTactical,
}: AuctionStockDetailPanelProps) {
  const standaloneLegacy =
    canLaunchTactical === undefined &&
    item.strategy_tags === undefined &&
    !item.is_observation &&
    !item.is_sector_supplement &&
    item.verdict_tier !== "LOCKED_LIMIT";
  const allowTactical =
    (canLaunchTactical ?? !historical) && (isV6MainPoolCandidate(item) || standaloneLegacy);
  const brief = item.brief || {};
  const patternTag = auctionDisplayText(history?.pattern_tag);
  // The matrix may have a last-minute change even before the trajectory is archived.
  const tail = formatTailDetailLine(item, true);
  const cases = Array.isArray(trace?.fewshot_ids_json) ? trace.fewshot_ids_json.length : null;
  const series = history?.daily_series ?? [];
  const count = (v: unknown, suffix: string, digits = 0) =>
    typeof v === "number" && Number.isFinite(v) ? fmtPrice(v, digits) + suffix : "待核";
  const validAfter = series.filter((d) => d.after_auc_pct !== null);
  const avgAuc = series.length > 0 ? series.reduce((acc, d) => acc + d.auc_pct_chg, 0) / series.length : null;
  const avgAfter =
    validAfter.length > 0
      ? validAfter.reduce((acc, d) => acc + Number(d.after_auc_pct ?? 0), 0) / validAfter.length
      : null;

  return (
    <div className="min-w-0 space-y-2 rounded-[var(--subtle-radius)] bg-app/70 p-2 text-[11px]">
      {loading && !history ? (
        <div className="py-8 text-center text-ink2">正在加载 09:15–09:25 竞价分时与近 10 日历史轨迹...</div>
      ) : (
        <>
          <div className={`grid grid-cols-1 gap-3 lg:grid-cols-2 ${tail ? "lg:gap-y-0 lg:rounded-lg lg:bg-panel lg:p-2.5" : ""}`}>
            <div className={`min-w-0 rounded-lg bg-panel p-2.5 ${tail ? "lg:contents" : ""}`}>
              <div className="min-w-0">
                <div className="mb-1.5 flex flex-wrap items-center justify-between gap-1.5">
                  <div className="flex items-center gap-1.5 font-semibold text-ink1">
                    <Activity className="h-3.5 w-3.5 text-optic" />
                    <span className="font-mono-num tabular-nums">09:15–09:25 竞价分时轨迹（撮合涨幅与未匹配买卖量）</span>
                  </div>
                  {allowTactical && (
                    <span
                      onClickCapture={(e) => {
                        if (!allowTactical || (onBeforeTactical && !onBeforeTactical(item))) {
                          e.stopPropagation();
                          e.preventDefault();
                        }
                      }}
                    >
                      <AuctionTacticalLaunch item={item} />
                    </span>
                  )}
                  {history && patternTag && (
                    <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${patternToneCls(history.pattern_tone)}`}>
                      {patternTag}
                    </span>
                  )}
                </div>
                <AuctionIntradayTickChart ticks={history?.ticks ?? []} />
              </div>

              {tail && <TailTrajectory item={item} line={tail} />}

              {history?.seal_timeline && history.seal_timeline.length > 0 && (
                <div className="font-mono-num tabular-nums mt-2 flex flex-wrap items-center gap-1.5 border-t border-hairline/70 pt-1.5 text-[10px] text-ink2 lg:col-span-2">
                  <span className="font-sans font-semibold text-gold">封单演变</span>
                  {history.seal_timeline.map((sf) => (
                    <span key={sf.time} className="rounded bg-subtle px-1.5 py-0.5 text-ink1">
                      {sf.time} <b>{count(sf.seal_wan, "万")}</b>
                    </span>
                  ))}
                </div>
              )}
            </div>

            <div className={`min-w-0 rounded-lg bg-panel p-2.5 lg:col-start-2 lg:row-start-1 ${tail ? "lg:p-0" : ""}`}>
              <div className="mb-1.5 flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex items-center gap-1.5 font-semibold text-ink1">
                  <CalendarRange className="h-3.5 w-3.5 text-gold" />
                  <span>
                    {series.length ? "近 " + series.length + " 次竞价与收盘表现" : "竞价与收盘表现"}
                  </span>
                </div>
                {avgAuc !== null && (
                  <div className="font-mono-num tabular-nums flex items-center gap-2 text-[10px] text-ink2">
                    <span>
                      均竞价 <b className={avgAuc >= 0 ? "text-up" : "text-down"}>{fmtPct(avgAuc)}</b>
                    </span>
                    {avgAfter !== null && (
                      <span>
                        收盘较竞价{" "}
                        <b className={avgAfter >= 0 ? "text-up" : "text-down"}>{fmtPct(avgAfter)}</b>
                      </span>
                    )}
                  </div>
                )}
              </div>

              <AuctionMultiDayHistoryChart series={series} />
            </div>
          </div>

          <div className="min-w-0 rounded-lg bg-panel px-3 py-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 font-semibold text-ink1">
                <ShieldCheck className="h-3.5 w-3.5 text-optic" />
                <span>
                  竞价依据　{item.auc_net_wan !== 0 ? "净额 " + count(item.auc_net_wan, " 万") + "　" : ""}
                  {item.peer_rank > 0 && item.peer_rank !== 99 ? "板块第 " + item.peer_rank + " 名　" : ""}
                  量比 {item.auc_vol_ratio > 0 ? count(item.auc_vol_ratio, " 倍", 1) : "待核"}
                </span>
              </div>
              <div className="font-mono-num tabular-nums flex flex-wrap items-center gap-3 text-[11px] text-ink2">
                <span>十日涨幅 {fmtPct(brief.ret_10d)}</span>
                <span>昨日连板 {count(brief.prev_boards, " 板")}</span>
                <span>流通市值 {count(brief.circ_mv_yi, " 亿", 1)}</span>
                {!item.is_sector_supplement && (
                  <span>风险分 {item.k3_risk > 0 ? count(item.k3_risk, "") : "待核"}</span>
                )}
              </div>
            </div>
            {cases != null && (
              <span className="text-ink2">
                当时引用历史案例 <b className="font-mono-num tabular-nums">{cases}</b> 条
              </span>
            )}
            {trace && typeof trace.rationale === "string" && trace.rationale && (
              <div className="mt-1.5 rounded bg-subtle/60 px-2.5 py-1.5 text-ink1">{trace.rationale}</div>
            )}
          </div>
        </>
      )}
    </div>
  );
}

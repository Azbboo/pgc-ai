"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { ArrowLeft, ArrowUpRight, History, RefreshCw } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { request } from "@/lib/httpClient";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { useSearchParams } from "next/navigation";
import { setFilters } from "@/components/theme/discoveryRoute";
import { researchCursor } from "@/lib/marketDate";
import { useSheetField } from "@/hooks/useSheetField";
import { isLocalDay, latestResearch } from "@/lib/decisionSource";
import { useAuthStore } from "@/stores/useTerminalStore";
import { CandlePlot } from "@/components/replay/graphics/CandlePlot";
import { dailyRows } from "@/components/replay/graphics/series";
import { changeThrough } from "./priceEvidence";
import type { ReplayWindow } from "@/components/replay/model";
import { useStudy } from "@/hooks/useStudy";
import { DecisionLog } from "./DecisionLog";
import { EventLane } from "./EventLane";
import styles from "./DatedResearch.module.css";

export function datedRows(data: ReplayWindow | undefined, symbol: string, day: string) {
  if (!data || data.dates.at(-1) !== day) return;
  const stock = data.stocks.find((s) => s.symbol === symbol);
  if (!stock || stock.bars.length !== data.dates.length) return;
  const rows = dailyRows(stock, data.dates, data.dates.length - 1);
  if (!rows.length) return;
  return { stock, rows };
}

type Props = { preview?: boolean; symbol: string; day: string; sourceHref?: string; sourceEvidence?: string };

export function DatedResearch({ symbol, day, sourceHref, sourceEvidence, preview }: Props) {
  const study = useStudy();
  const params = useSearchParams();
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const [layer, toggle] = useSheetField<"price" | "events" | "decisions">(
    ["inspection", preview ? "preview" : "page", symbol, day].join("/"),
    "price"
  );
  const showEvents = layer === "events";
  const [selection, setSelection] = useState<string | null>(null);
  const valid = Boolean(symbol && isLocalDay(day));
  const showDecisions = layer === "decisions" && valid;
  const query = useQuery({
    enabled: valid,
    queryKey: ["dated-research", owner, symbol, day],
    queryFn: ({ signal }) =>
      request<ReplayWindow>(
        "/market/replay?" +
          new URLSearchParams({
            symbols: symbol,
            days: "60",
            as_of: day,
          }),
        { signal }
      ),
    gcTime: 0,
    staleTime: 60_000,
    retry: false,
  });
  const source = useMemo(() => datedRows(query.data, symbol, day), [query.data, symbol, day]);
  const cursor = preview ? selection : researchCursor(params);
  const chosen = cursor ?? day;
  const index = source?.rows.findIndex((r) => r.time === chosen) ?? -1;
  // Clip the plot, legend, overlays and summary together. Later dates remain navigation targets only.
  const view = useMemo(
    () => (index < 0 || !source ? undefined : { ...source, rows: source.rows.slice(0, index + 1) }),
    [source, index]
  );
  const select = (i: number | null) => {
    const target = i === null ? null : (source?.rows[i]?.time ?? null);
    if (preview) setSelection(target);
    else setFilters({ reviewAt: target });
  };
  const row = view?.rows[index];
  const bar = view?.stock.bars[index];
  const replay = "/replay?" + new URLSearchParams({ focus: symbol, day: chosen, cutoff: "1" });
  return (
    <div className={preview ? styles.page : `pgc-workspace-frame ${styles.page}`} data-research-symbols={symbol} data-research-day={chosen}>
      {!preview && (
        <header className="flex flex-wrap items-center gap-1 px-2 py-1">
          <Link href={sourceHref ?? "/theme"} className="desk-button">
            <ArrowLeft size={14} />
            返回来源
          </Link>
          {valid && view && (
            <button
              className="desk-button"
              aria-pressed={showEvents}
              onClick={() => toggle(showEvents ? "price" : "events")}
            >
              {showEvents ? "返回价格核对" : "事件与价格"}
            </button>
          )}
          {valid && owner && (
            <button
              className="desk-button"
              aria-pressed={showDecisions}
              onClick={() => toggle(showDecisions ? "price" : "decisions")}
            >
              {showDecisions ? "返回行情" : "当时的决策"}
            </button>
          )}
          {valid && view && (
            <button
              className="desk-button !text-optic"
              onClick={() =>
                study({
                  symbols: [symbol],
                  focus: symbol,
                  source: "当日研究 · " + view.stock.name,
                  period: "日线",
                  adjustment: "未复权",
                  toDay: chosen,
                  question: "只核对截止当时已知的行情、同业背景与风险。",
                  intent: "deep",
                })
              }
            >
              研究当日
            </button>
          )}
          {valid && (
            <>
              <Link className="desk-button" href={replay}>
                <History size={14} />
                当日回放
              </Link>
              <Link className="desk-button ml-auto !text-optic" href={latestResearch(params, symbol)}>
                最新研究
                <ArrowUpRight size={14} />
              </Link>
            </>
          )}
        </header>
      )}
      <div data-research-grid className={styles.body} data-decisions={showDecisions}>
        <section data-research-pane className="flex min-h-0 min-w-0 flex-col">
          <div className="px-4 pb-2 pt-4">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-lg font-semibold">{view?.stock.name ?? "当日研究"}</h1>
              <b className="font-mono-num text-xs text-ink2">{symbol.split(".")[0]}</b>
              {valid && (
                <span className="ml-auto text-xs text-gold">
                  未复权 · 截至 <time className="font-mono-num">{chosen}</time>
                </span>
              )}
              {chosen !== day && (!showEvents || !view) && (
                <button className="desk-button !text-optic" onClick={() => select(null)}>
                  回到截止日
                </button>
              )}
            </div>
            {sourceEvidence && chosen === day && (
              <p className="mt-2 break-words text-xs leading-5 text-ink2">{sourceEvidence}</p>
            )}
          </div>
          {!view ? (
            <div
              role="status"
              className="grid min-h-48 flex-1 place-content-center p-5 text-center text-xs text-ink2"
            >
              {!valid ? (
                "请从板块或选股列表选择有效的日期和股票。"
              ) : query.isFetching ? (
                "正在核对历史记录…"
              ) : (
                <button className="desk-button" onClick={() => void query.refetch()}>
                  <RefreshCw size={14} />
                  未取得对应日记录，重新核对
                </button>
              )}
            </div>
          ) : showEvents ? (
            <EventLane
              name={view.stock.name}
              rows={view.rows}
              symbol={symbol}
              day={chosen}
              cursor={cursor ? index : null}
              onCursor={select}
            />
          ) : (
            <>
              <div className="flex items-center gap-3 px-4 pb-2 text-xs">
                <time className="font-mono-num">{row?.time}</time>
                <b className="font-mono-num text-lg">{bar ? fmtPrice(bar.close) : "当日缺价"}</b>
                {bar && <span className={"font-mono-num " + tone(bar.pct_chg)}>{fmtPct(bar.pct_chg)}</span>}
              </div>
              <div className={styles.chart}>
                {view.rows.some((r) => r.candle) ? (
                  <CandlePlot rows={view.rows} name={view.stock.name} selected={index} onSeek={select} />
                ) : (
                  <p className="p-4 text-xs text-ink2">区间内没有完整的日线记录。</p>
                )}
              </div>
            </>
          )}
        </section>
        {showDecisions && (
          <section data-research-pane className="flex min-h-0 min-w-0 flex-col">
            <DecisionLog symbol={symbol} day={chosen} />
          </section>
        )}
        {view && layer === "price" && (
          <section data-research-pane className="flex min-h-0 flex-col text-xs">
            <div className="px-4 pb-2 pt-4">
              <dl className="grid grid-cols-3 gap-3">
                {[
                  ["开盘", fmtPrice(row?.candle?.open)],
                  ["最高", fmtPrice(row?.candle?.high)],
                  ["最低", fmtPrice(row?.candle?.low)],
                  ["近五日", fmtPct(changeThrough(view.rows, index))],
                  ["五日均线", fmtPrice(row?.ma5)],
                  ["十日均线", fmtPrice(row?.ma10)],
                ].map(([label, value]) => (
                  <div key={label}>
                    <dt className="text-ink2">{label}</dt>
                    <dd className="font-mono-num mt-1 text-sm">{value}</dd>
                  </div>
                ))}
              </dl>
              <p className="mt-3 leading-5 text-ink2">
                五日涨跌按每日参考昨收计算。选中更早的日期后，只展示截至当日的数值和记录。
              </p>
            </div>
            <div className={styles.head}>
              <span>日期</span>
              <span>收盘</span>
              <span>涨跌幅</span>
              <span>成交额（亿）</span>
            </div>
            <div className="desk-scroll min-h-0 flex-1 overflow-auto">
              {[...(source?.rows ?? view.rows)].reverse().map((r) => {
                if (r.index > index)
                  return (
                    <button className={styles.entry} key={r.time} onClick={() => select(r.index)}>
                      <time title={r.time}>{r.time.slice(2)}</time>
                      <span className="col-span-3 text-optic">查看该日收盘</span>
                    </button>
                  );
                const b = view.stock.bars[r.index];
                return (
                  <button
                    className={styles.entry}
                    key={r.time}
                    aria-pressed={index === r.index}
                    onClick={() => select(r.index)}
                  >
                    <time title={r.time}>{r.time.slice(2)}</time>
                    <span>{fmtPrice(b?.close)}</span>
                    <span className={tone(b?.pct_chg)}>{fmtPct(b?.pct_chg)}</span>
                    <span>{fmtPrice(r.amount)}</span>
                  </button>
                );
              })}
            </div>
          </section>
        )}
      </div>
    </div>
  );
}

function tone(n?: number | null) {
  return n == null || !n ? "text-ink2" : n > 0 ? "text-up" : "text-down";
}

"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, ChevronRight, RotateCcw } from "lucide-react";
import { researchNotesApi, type ResearchEvent } from "@/lib/researchNotesApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { request } from "@/lib/httpClient";
import { CandlePlot } from "@/components/replay/graphics/CandlePlot";
import { dailyRows, type DailyRow } from "@/components/replay/graphics/series";
import type { ReplayWindow } from "@/components/replay/model";
import { checkTime } from "./notebookModel";
import { fmtPct } from "@/lib/formatters";
import { movementAfter } from "./priceEvidence";
import { alignEvidence, type Origin } from "./evidenceAxis";
import styles from "./DatedResearch.module.css";

const filters = { all: "全部", public: "披露", signal: "入选", note: "判断", plan: "计划" } as const;
const empty: DailyRow[] = [];
export function EventLane({
  symbol,
  name,
  rows: provided,
  day,
  add,
  focus,
  cursor,
  onCursor,
}: {
  cursor?: number | null;
  onCursor?: (index: number | null) => void;
  symbol: string;
  name: string;
  rows?: DailyRow[];
  day?: string;
  add?: (event: ResearchEvent) => void;
  focus?: string;
}) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const hidden = useTerminalStore((s) => s.hideSymbols || s.hideResearch || s.privacyMode);
  const token = useAuthStore((s) => s.accessToken);
  const [selectedDay, setSelectedDay] = useState<string>(),
    [origin, setOrigin] = useState<Origin>("all");
  const [more, setMore] = useState(12);
  const prices = useQuery({
    queryKey: ["event-prices", symbol],
    gcTime: 0,
    staleTime: 60000,
    retry: 1,
    enabled: !provided && !hidden && !!symbol,
    queryFn: ({ signal }) =>
      request<ReplayWindow>("/market/replay?" + new URLSearchParams({ symbols: symbol, days: "60" }), {
        signal,
      }),
  });
  const rows = useMemo(() => {
    if (provided) return provided;
    const dates = prices.data?.dates,
      stock = prices.data?.stocks.find((x) => x.symbol === symbol);
    if (!dates || !stock || stock.bars.length !== dates.length) return empty;
    return dailyRows(stock, dates, dates.length - 1);
  }, [provided, prices.data, symbol]);
  const since = rows[0]?.time ?? new Date(Date.now() - 90 * 86400_000).toISOString().slice(0, 10);
  const source = useQuery({
    queryKey: ["research-events", owner, symbol, since, day ?? "now"],
    gcTime: 0,
    retry: 1,
    staleTime: 30_000,
    enabled: !!symbol && !hidden && (!!provided || !prices.isLoading),
    queryFn: ({ signal }) => researchNotesApi.events(token, symbol, since, signal, day),
  });
  const pick = onCursor ? cursor : rows.findIndex((r) => r.time === selectedDay);
  const selected = pick != null && rows[pick] ? pick : null;
  const select = (index: number | null) =>
    onCursor ? onCursor(index) : setSelectedDay(index === null ? undefined : rows[index]?.time);
  const { dated, annotated, lastVisible } = useMemo(
    () => alignEvidence(rows, source.data?.events ?? [], symbol, source.data?.until ?? "", origin, selected),
    [source.data, symbol, rows, origin, selected]
  );
  const visible = useMemo(
    () => (selected == null ? annotated : annotated.slice(0, selected + 1)),
    [annotated, selected]
  );
  if (hidden) return null;
  const focusAt = focus ? dated.findIndex((r) => r.entry.id === focus) : -1;
  const list = focusAt > 0 ? [dated[focusAt], ...dated.filter((_, i) => i !== focusAt)] : dated;
  return (
    <div
      className={styles.lane}
      data-research-symbols={symbol}
      data-research-day={selected == null ? day : rows[selected].time}
    >
      <div className="flex flex-wrap items-center gap-x-1 border-b border-hairline py-1">
        {Object.entries(filters).map(([key, title]) => (
          <button
            className="desk-button"
            key={key}
            aria-pressed={origin === key}
            onClick={() => {
              setOrigin(key as Origin);
              setMore(12);
            }}
          >
            {title}
          </button>
        ))}
        <div className="ml-auto flex items-center gap-1">
          {selected !== null ? (
            <button className="desk-button !text-gold" title="恢复全部可见日期" onClick={() => select(null)}>
              <RotateCcw size={12} />
              截至 <time className="font-mono-num">{rows[selected].time}</time> 收盘
            </button>
          ) : (
            <span className="px-1 text-ink2">未复权 · 北京时间</span>
          )}
        </div>
      </div>
      <div className={styles.eventChart}>
        {visible.some((r) => r.candle) ? (
          <CandlePlot rows={visible} name={name} marks={false} selected={selected} onSeek={select} />
        ) : (
          <p className="p-3 text-ink2">
            {prices.isLoading ? "正在核对行情…" : "区间内没有可用日线，事件仍按首次可见时间排列。"}
          </p>
        )}
      </div>
      <p className="my-2 flex flex-wrap items-center gap-x-3 text-ink2">
        <span className="flex items-center gap-1">
          <i className="size-1.5 rounded-full bg-optic" />
          公开与选股
        </span>
        <span className="flex items-center gap-1">
          <i className="size-1.5 rounded-full bg-purpleWarn" />
          个人记录
        </span>
        <span>
          点日线核对当时已知的事件。盘后消息移至下一次收盘，后续涨跌从对应收盘后按每日参考昨收计算。
        </span>
      </p>
      <div className={styles.stream}>
        {source.isError ? (
          <button className="desk-button" onClick={() => void source.refetch()}>
            事件读取失败，重新核对
          </button>
        ) : prices.isLoading || source.isLoading ? (
          <p>正在对齐时间…</p>
        ) : !dated.length ? (
          <p className="py-3 text-ink2">没有符合范围、可核对时间的事件。时间不明确的消息未上图。</p>
        ) : null}
        {source.data?.truncated && <p className="text-gold">仅展示最近 500 条记录。</p>}
        {list.slice(0, more).map(({ entry: e, index }) => (
          <article
            key={e.id}
            className={styles.event}
            data-pinned={e.id === focus || selected === index}
            data-personal={e.origin === "note" || e.origin === "plan"}
          >
            <div className="flex min-w-0 flex-1 flex-col gap-1">
              <div className="flex flex-wrap items-center gap-x-2 text-ink2">
                <span className="text-ink1">{e.kind}</span>
                <time className="font-mono-num" title="系统首次可见">
                  {checkTime(e.first_seen)}
                </time>
                <span>{e.source}</span>
                {e.released_at && (
                  <span>
                    公开 <time className="font-mono-num">{checkTime(e.released_at)}</time>
                  </span>
                )}
              </div>
              <p className="break-words text-[13px] font-medium">
                {e.title}{" "}
                {e.url && (
                  <a className="text-xs text-optic" href={e.url} target="_blank" rel="noreferrer">
                    原文
                    <ArrowUpRight size={12} className="inline" />
                  </a>
                )}
              </p>
              {e.detail && <p className="break-words text-ink2">{e.detail}</p>}
              {index >= 0 && rows[index]?.close && (
                <div
                  className="flex flex-wrap items-center gap-x-3 text-[11px] text-ink2"
                  aria-label="事件对应收盘之后的涨跌幅"
                >
                  <span>后续涨跌</span>
                  {[1, 3, 5].map((n) => {
                    const pct = movementAfter(rows, index, n, lastVisible);
                    return (
                      <span key={n}>
                        {n} 日{" "}
                        <b
                          className={
                            "font-mono-num font-medium " +
                            (pct == null || pct === 0 ? "" : pct > 0 ? "text-up" : "text-down")
                          }
                        >
                          {index + n > lastVisible ? "待观察" : pct == null ? "缺行情" : fmtPct(pct)}
                        </b>
                      </span>
                    );
                  })}
                </div>
              )}
              <div className="flex flex-wrap items-center gap-3">
                {index < 0 ? (
                  <span className="text-ink2">还没有后续收盘记录</span>
                ) : (
                  <button className="inline-flex items-center text-optic" onClick={() => select(index)}>
                    核对 <time className="font-mono-num mx-1">{rows[index].time}</time>
                    {rows[index].candle ? "收盘" : "当日缺价"}
                    <ChevronRight size={12} />
                  </button>
                )}
                {add && (
                  <button className="desk-button !text-optic" onClick={() => add(e)}>
                    引用到笔记
                  </button>
                )}
              </div>
            </div>
          </article>
        ))}
        {list.length > more && (
          <button className="desk-button w-full" onClick={() => setMore(more + 20)}>
            查看更早事件
          </button>
        )}
      </div>
    </div>
  );
}

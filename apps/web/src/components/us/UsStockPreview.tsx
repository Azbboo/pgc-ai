"use client";

import { composing } from "@/lib/composition";
import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, ChevronLeft, ChevronRight, RefreshCw, X } from "lucide-react";
import Link from "next/link";
import { PreviewFrame, PreviewHeading } from "@/components/modals/PreviewFrame";
import styles from "@/components/modals/StockPreview.module.css";
import { useRealtimeTickStore, useTerminalStore, type UsKlinePeriod } from "@/stores/useTerminalStore";
import { fmtPct } from "@/lib/formatters";
import { fmtUsd } from "@/lib/usOptionsHelpers";
import { usApi } from "@/lib/usApi";
import { useQuoteClock } from "./useQuoteClock";
import { latestQuote, marketStatus } from "./usMarketState";
import { easternStamp } from "./usSession";
import { UsUnderlyingKlineChart } from "./UsUnderlyingKlineChart";
import { Identity } from "./research/DirectoryView";
import { stocks, tone } from "./research/links";
import { useDirectory } from "./research/useDirectory";

function Company({ symbol }: { symbol: string }) {
  const result = useDirectory(symbol, 0, 10);
  const item = result.data?.rows.find((i) => i.symbol === symbol);
  return (
    <div className="mx-auto w-full max-w-3xl px-4 py-6 sm:py-12">
      {item ? (
        <Identity item={item} />
      ) : result.waiting ? (
        "正在核对证券目录…"
      ) : (
        <button className="desk-button" onClick={() => void result.refetch()}>
          暂未找到该证券，重新查询
        </button>
      )}
    </div>
  );
}

function Underlying({ symbol }: { symbol: string }) {
  const [period, setPeriod] = useState<UsKlinePeriod>(() => useTerminalStore.getState().usKlinePeriod);
  const quote = useQuery({
    queryKey: ["us", "quote", symbol, period],
    queryFn: () => usApi.quote(symbol, period, 120),
    retry: false,
    staleTime: 15_000,
    refetchOnWindowFocus: false,
  });
  const bundle = quote.data?.symbol === symbol ? quote.data : undefined;
  const source = useRealtimeTickStore((s) => s.usTicks[symbol]);
  const { price, tick } = latestQuote(symbol, bundle, source, useQuoteClock());
  const stamp = easternStamp(price?.timestamp_et);
  return (
    <>
      <div className="flex flex-wrap items-center gap-3 px-4 pt-3">
        {price && (
          <span className={"font-mono-num text-xl font-semibold " + tone(price.pct_chg)}>
            {fmtUsd(price.price)}
          </span>
        )}
        {price && <b className={"font-mono-num text-sm " + tone(price.pct_chg)}>{fmtPct(price.pct_chg)}</b>}
        <span className="text-ink2">{quote.isPending ? "正在读取行情…" : marketStatus(price)}</span>
        {price && (
          <time className="font-mono-num text-ink2">美东 {stamp || price.trade_date || "时间待核"}</time>
        )}
        <button
          type="button"
          className="desk-button ml-auto"
          disabled={quote.isFetching}
          aria-label="刷新正股行情"
          onClick={() => void quote.refetch()}
        >
          <RefreshCw size={15} className={quote.isFetching ? "animate-spin" : ""} />
        </button>
      </div>
      <div className="flex items-center gap-3 p-3">
        <div className={styles.strip} role="group" aria-label="快览周期">
          {(
            [
              ["intraday", "分时"],
              ["day", "日线"],
              ["week", "周线"],
            ] as const
          ).map(([id, label]) => (
            <button key={id} aria-pressed={period === id} onClick={() => setPeriod(id)}>
              {label}
            </button>
          ))}
        </div>
        {quote.isError && <span className="text-gold">行情暂时无法更新</span>}
      </div>
      <div className="min-h-56 flex-1">
        <UsUnderlyingKlineChart
          area="preview"
          key={symbol + period}
          symbol={symbol}
          period={period}
          structure={null}
          showGexOverlay={false}
          bars={bundle?.source_mode === "unavailable" ? [] : (bundle?.bars ?? [])}
          liveTick={tick}
          unavailableReason={bundle?.unavailable_reason}
          loading={quote.isPending}
        />
      </div>
    </>
  );
}

export function UsStockPreview() {
  const symbol = useTerminalStore((s) => s.quickViewSymbol ?? "");
  const index = useTerminalStore((s) => s.quickViewIndex);
  const queue = useTerminalStore((s) => s.quickViewQueue);
  const step = useTerminalStore((s) => s.stepQuickView);
  const close = useTerminalStore((s) => s.closeQuickView);
  const item = queue[index];
  const core = item?.usAccess === "core";
  const back = () => {
    const s = useTerminalStore.getState();
    s.closeQuickView();
    s.setUsSelectedSymbol(symbol);
    s.setActiveView("us_options");
  };
  return (
    <PreviewFrame
      onKeyDown={(e) => {
        if (
          e.defaultPrevented ||
          composing(e.nativeEvent) ||
          e.ctrlKey ||
          e.shiftKey ||
          e.altKey ||
          e.metaKey ||
          e.repeat ||
          !(e.target instanceof HTMLElement) ||
          e.target.closest('[role="dialog"]') !== e.currentTarget ||
          e.target.isContentEditable ||
          e.target.closest("input,textarea,select")
        )
          return;
        if (["ArrowLeft", "ArrowRight", "j", "k"].includes(e.key) && queue.length > 1) {
          e.preventDefault();
          step(e.key === "ArrowLeft" || e.key === "k" ? -1 : 1);
        } else if (core && e.key === "Enter" && e.target === e.currentTarget) back();
      }}
    >
      <PreviewHeading className="flex items-center gap-2 px-2 pt-1">
        {queue.length > 1 && (
          <div className={styles.step}>
            <button aria-label="上一只" onClick={() => step(-1)}>
              <ChevronLeft size={16} />
            </button>
            <span className="font-mono-num">
              {index + 1} / {queue.length}
            </span>
            <button aria-label="下一只" onClick={() => step(1)}>
              <ChevronRight size={16} />
            </button>
          </div>
        )}
        <Dialog.Title className="font-mono-num text-base font-semibold" aria-live="polite">
          {symbol}
          <span className="sr-only"> 快览</span>
        </Dialog.Title>
        <span className="min-w-0 flex-1 truncate text-ink2">{item?.name}</span>
        <Dialog.Close aria-label="关闭快览" className={styles.close}>
          <X size={19} />
        </Dialog.Close>
      </PreviewHeading>
      <section
        className="flex min-h-0 flex-1 flex-col overflow-y-auto rounded-card bg-panel"
        onClickCapture={(e) => {
          if (e.target instanceof Element && e.target.closest('a[href^="/"]')) close();
        }}
      >
        {core ? <Underlying symbol={symbol} /> : <Company key={symbol} symbol={symbol} />}
      </section>
      {core && (
        <footer className={styles.actions}>
          <button type="button" className="desk-button !text-optic" onClick={back}>
            期权链
            <ArrowUpRight size={14} />
          </button>
          <Link className="desk-button" href={stocks("chart", symbol)} onClick={close}>
            正股行情
          </Link>
          <Link className="desk-button" href={stocks("financials", symbol)} onClick={close}>
            财报研究
          </Link>
          <Link className="desk-button" href={stocks("world", symbol)} onClick={close}>
            查产业关联
          </Link>
        </footer>
      )}
    </PreviewFrame>
  );
}

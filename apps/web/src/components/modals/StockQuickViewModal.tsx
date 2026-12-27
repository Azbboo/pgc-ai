"use client";

import { composing } from "@/lib/composition";
import * as Dialog from "@radix-ui/react-dialog";
import {
  ArrowUpRight,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  History,
  NotebookPen,
  Grid2X2,
  Plus,
  Star,
  X,
} from "lucide-react";
import { PreviewFrame, PreviewHeading } from "./PreviewFrame";
import { useState, type KeyboardEvent } from "react";
import { FollowToggleButton } from "@/components/shared/FollowToggleButton";
import { StockIntelTab } from "@/components/workstation/StockIntelTab";
import { useChartQuote } from "@/components/workstation/useChartQuote";
import { useSmallWorkspace } from "@/hooks/useNarrowScreen";
import { useQuoteClock } from "@/hooks/useQuoteClock";
import { observedAmount, periodWords, quoteChange } from "@/lib/klineHelpers";
import { chartTick } from "@/lib/domesticQuote";
import { fmtPct, fmtPrice, fmtRatio } from "@/lib/formatters";
import { stockIntent } from "@/lib/stockIntents";
import { useQueryClient } from "@tanstack/react-query";
import { useInTodayPlan, updateStockList, usePendingList, type StockList } from "@/lib/stockLists";
import { useAuthStore, useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";
import { PreviewChart, previewDefaults, type PreviewPeriod } from "./PreviewChart";
import styles from "./StockPreview.module.css";

function PreviewActions({ symbol, name, planning }: { symbol: string; name: string; planning: boolean }) {
  const watching = useTerminalStore((s) => s.watchlistItems.some((item) => item.symbol === symbol));
  const cache = useQueryClient();
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const pending = usePendingList();
  const disabled = (list: StockList) => !!owner && pending[list]?.owner === owner;
  return (
    <>
      <button
        type="button"
        className="desk-button"
        disabled={disabled("watch")}
        aria-pressed={watching}
        title={watching ? "移出自选 (W)" : "加入自选 (W)"}
        onClick={() => updateStockList("watch", symbol, name)}
      >
        <Star size={14} fill={watching ? "currentColor" : "none"} />
        {watching ? "已自选" : "自选"}
        <kbd>W</kbd>
      </button>
      <button
        type="button"
        className="desk-button"
        disabled={disabled("plan")}
        aria-pressed={planning}
        aria-keyshortcuts="P R"
        title="切换今日预案（P 或 R）"
        onClick={() => updateStockList("plan", symbol, name, cache, planning)}
      >
        <Plus size={14} />
        {planning ? "移出今日预案" : "加入今日预案"}
        <kbd>P</kbd>
      </button>
      <button type="button" className="desk-button" onClick={() => stockIntent("plan", symbol)}>
        <NotebookPen size={14} />
        制定正式预案
      </button>
      <FollowToggleButton
        targetType="STOCK"
        targetKey={symbol}
        targetName={name}
        size="sm"
        followedLabel="已关注"
        unfollowedLabel="关注动态"
      />
    </>
  );
}

function CurrentStock() {
  const cache = useQueryClient();
  const symbol = useTerminalStore((s) => s.quickViewSymbol ?? "");
  const planning = useInTodayPlan(symbol);
  const queue = useTerminalStore((s) => s.quickViewQueue);
  const title = useTerminalStore((s) => s.quickViewQueueTitle);
  const index = useTerminalStore((s) => s.quickViewIndex);
  const step = useTerminalStore((s) => s.stepQuickView);
  const open = useTerminalStore((s) => s.openFullWatch);
  const quad = useTerminalStore((s) => s.loadIntoQuad);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideResearch);
  const [period, setPeriod] = useState<PreviewPeriod>(() => {
    const p = useTerminalStore.getState().klinePeriod;
    return p === "intraday" ? "day" : p;
  });
  const [range, setRange] = useState(() => useTerminalStore.getState().klineRange);
  const [defaults] = useState(previewDefaults);
  const [intel, setIntel] = useState(false);
  const narrow = useSmallWorkspace();
  const quote = useChartQuote(symbol, period, range);
  const { data } = quote;
  const tick = chartTick(
    symbol,
    data,
    useRealtimeTickStore((s) => s.liveTicks[symbol]),
    useQuoteClock()
  );
  const price = tick?.price ?? data?.quote.price;
  const change = tick ? tick.pct_chg : quoteChange(data?.quote);
  const amount = observedAmount(data?.quote);
  const words = periodWords(period);
  const tone = !change ? "text-ink1" : change > 0 ? "text-up" : "text-down";
  const code = symbol.split(".")[0];
  const label = data?.name || queue[index]?.name;
  const name = !label || label === symbol ? code : label;
  const canFlip = queue.length > 1 && index >= 0;
  const same = () => useTerminalStore.getState().quickViewSymbol === symbol;
  function keyboard(e: KeyboardEvent<HTMLDivElement>) {
    const target = e.target;
    if (
      e.defaultPrevented ||
      e.metaKey ||
      e.ctrlKey ||
      e.altKey ||
      e.shiftKey ||
      composing(e.nativeEvent) ||
      !(target instanceof HTMLElement) ||
      target.isContentEditable ||
      !same() ||
      target.closest('[role="dialog"]') !== e.currentTarget ||
      target.closest('input, textarea, select, [role="menu"], [role="textbox"], [role="slider"]')
    )
      return;
    const key = e.key.toLowerCase();
    if (e.repeat) return;
    const direction = key === "arrowleft" || key === "k" ? -1 : key === "arrowright" || key === "j" ? 1 : 0;
    if (canFlip && direction) {
      e.preventDefault();
      step(direction);
    } else if (key === "enter" && !target.closest('button, a, [role="button"]')) {
      e.preventDefault();
      open(symbol);
    } else if (key === "q") {
      e.preventDefault();
      quad(symbol, undefined, true);
    } else if (!hidden && ["w", "p", "r"].includes(key)) {
      e.preventDefault();
      void updateStockList(key === "w" ? "watch" : "plan", symbol, name, cache, planning);
    }
  }

  return (
    <PreviewFrame onKeyDown={keyboard}>
      <PreviewHeading className={styles.top}>
        <div className={styles.identity} aria-live="polite" aria-atomic="true">
          <Dialog.Title title={name}>
            {name}
            <span className="sr-only">快览</span>
          </Dialog.Title>
          {name !== code && <span className="font-mono-num text-ink2">{code}</span>}
          {price != null && price > 0 && (
            <>
              <b className={"font-mono-num " + tone}>{fmtPrice(price)}</b>
              <span className={"font-mono-num " + tone}>
                {words.change}
                {fmtPct(change)}
              </span>
            </>
          )}
          {!!data?.industry && <span className={styles.industry}>{data.industry}</span>}
        </div>
        <div className={styles.expand}>
          <button type="button" className="desk-button" onClick={() => stockIntent("research", symbol)}>
            <BookOpen size={14} />
            情报与便签
          </button>
          <button
            type="button"
            className={styles.go}
            onClick={() => open(symbol)}
            title="进入实盘看盘 (回车)"
          >
            进入看盘
            <ArrowUpRight size={15} />
          </button>
        </div>
        <Dialog.Close aria-label="关闭快览" title="返回原列表" className={styles.close}>
          <X size={18} />
        </Dialog.Close>
        <div className={styles.info}>
          {canFlip && (
            <div className={styles.step}>
              <button aria-label="上一只" title="上一只 (←)" type="button" onClick={() => step(-1)}>
                <ChevronLeft size={16} />
              </button>
              <span className="font-mono-num" title={title}>
                {index + 1} / {queue.length}
              </span>
              <button aria-label="下一只" title="下一只 (→)" type="button" onClick={() => step(1)}>
                <ChevronRight size={16} />
              </button>
            </div>
          )}
          {canFlip && !hidden && title && <span className={styles.source}>{title}</span>}
          {!hidden && queue[index]?.tag && <span className={styles.source}>{queue[index].tag}</span>}
          {data && (
            <div className={styles.metrics}>
              <time className="font-mono-num">{data.latest_trade_date}</time>
              <span>
                {words.amount}{" "}
                <b className="font-mono-num">{amount == null ? "--" : fmtPrice(amount, 1) + " 亿"}</b>
              </span>
              <span>
                量比 <b className="font-mono-num">{fmtRatio(tick ? tick.vol_mult : data.quote.volMult)}</b>
              </span>
            </div>
          )}
          {narrow && (
            <div className={styles.strip}>
              <button type="button" aria-pressed={!intel} onClick={() => setIntel(false)}>
                行情
              </button>
              <button type="button" aria-pressed={intel} onClick={() => setIntel(true)}>
                情报
              </button>
            </div>
          )}
        </div>
      </PreviewHeading>
      <div className={styles.body} data-intel={narrow && intel}>
        <PreviewChart
          {...quote}
          symbol={symbol}
          tick={tick}
          period={period}
          range={range}
          setPeriod={setPeriod}
          setRange={setRange}
          defaults={defaults}
        />
        {(!narrow || intel) && (
          <aside className={styles.intel}>
            <StockIntelTab
              key={symbol}
              symbol={symbol}
              onAskIntelDiagnose={(question) => open(symbol, { rightTab: "copilot", question })}
            />
          </aside>
        )}
      </div>
      <footer className={styles.actions} data-stock-actions>
        {!hidden && <PreviewActions symbol={symbol} name={name} planning={planning} />}
        <button type="button" className="desk-button" onClick={() => quad(symbol, undefined, true)}>
          <Grid2X2 size={14} />
          四股同看<kbd>Q</kbd>
        </button>
      </footer>
    </PreviewFrame>
  );
}

function HistoricalStock({ day }: { day: string }) {
  const symbol = useTerminalStore((s) => s.quickViewSymbol ?? "");
  const queue = useTerminalStore((s) => s.quickViewQueue);
  const index = useTerminalStore((s) => s.quickViewIndex);
  const step = useTerminalStore((s) => s.stepQuickView);
  const close = useTerminalStore((s) => s.closeQuickView);
  const openFullWatch = useTerminalStore((s) => s.openFullWatch);
  const openDrillModal = useTerminalStore((s) => s.openDrillModal);
  const [period, setPeriod] = useState<PreviewPeriod>("day");
  const [range, setRange] = useState<"6m" | "1y" | "3y" | "all">("6m");
  const [defaults] = useState(previewDefaults);
  const quote = useChartQuote(symbol, period, range, false, day);
  const item = queue[index];
  const label = quote.data?.name || item?.name || symbol.slice(0, 6);
  return (
    <PreviewFrame
      onKeyDown={(e) => {
        if (
          e.defaultPrevented ||
          e.shiftKey ||
          e.repeat ||
          e.altKey ||
          e.metaKey ||
          e.ctrlKey ||
          composing(e.nativeEvent) ||
          !(e.target instanceof HTMLElement) ||
          e.target.isContentEditable ||
          e.target.closest('input,select,textarea,[role="textbox"]') ||
          e.target.closest('[role="dialog"]') !== e.currentTarget
        )
          return;
        const key = e.key.toLowerCase();
        if (["arrowleft", "k", "arrowright", "j"].includes(key) && queue.length > 1) {
          e.preventDefault();
          step(key === "arrowleft" || key === "k" ? -1 : 1);
        }
      }}
    >
      <PreviewHeading className="flex flex-wrap items-center gap-2 px-1">
        <Dialog.Title className="flex items-center gap-2 text-sm font-semibold">
          <span>{label}</span>
          <span className="font-mono-num text-xs text-ink2">{symbol}</span>
          <span className="font-mono-num rounded-subtle bg-gold/15 px-1.5 py-0.5 text-[11px] text-gold">
            历史参照 · {day}
          </span>
        </Dialog.Title>
        {queue.length > 1 && (
          <div className={styles.step}>
            <button aria-label="上一只" type="button" onClick={() => step(-1)}>
              <ChevronLeft size={16} />
            </button>
            <span className="font-mono-num">
              {index + 1} / {queue.length}
            </span>
            <button aria-label="下一只" type="button" onClick={() => step(1)}>
              <ChevronRight size={16} />
            </button>
          </div>
        )}
        <button
          type="button"
          className="desk-button ml-auto"
          onClick={() => {
            close();
            openDrillModal({ symbol, mode: "target" });
          }}
        >
          <History size={14} />
          K 线练盘
        </button>
        <button
          type="button"
          className="desk-button !text-optic"
          onClick={() => {
            close();
            openFullWatch(symbol, { layoutMode: "single" });
          }}
        >
          实盘看图
          <ArrowUpRight size={14} />
        </button>
        <Dialog.Close className={styles.close} aria-label="关闭快览">
          <X size={18} />
        </Dialog.Close>
      </PreviewHeading>
      <div className="min-h-0 flex-1 overflow-auto rounded-xl p-2">
        <PreviewChart
          {...quote}
          symbol={symbol}
          asOfDay={day}
          period={period}
          range={range}
          setPeriod={setPeriod}
          setRange={setRange}
          defaults={defaults}
        />
      </div>
    </PreviewFrame>
  );
}

export function StockQuickViewModal() {
  const day = useTerminalStore((s) => s.quickViewDay);
  return day ? <HistoricalStock day={day} /> : <CurrentStock />;
}

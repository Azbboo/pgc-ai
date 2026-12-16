"use client";

import { useContext } from "react";
import { UsMarketAccessContext } from "@/hooks/usePublicConfig";
import { composing } from "@/lib/composition";
import dynamic from "next/dynamic";
import * as Dialog from "@radix-ui/react-dialog";
import {
  ArrowUpRight,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  FolderPlus,
  Grid2X2,
  Plus,
  Star,
  X,
} from "lucide-react";
import Link from "next/link";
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
import { updateStockList, usePendingList, type StockList } from "@/lib/stockLists";
import { useAuthStore, useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";
import { PreviewChart, previewDefaults, type PreviewPeriod } from "./PreviewChart";
import styles from "./StockPreview.module.css";

function PreviewActions({ symbol, name }: { symbol: string; name: string }) {
  const watching = useTerminalStore((s) => s.watchlistItems.some((item) => item.symbol === symbol));
  const planning = useTerminalStore((s) => s.sopPicks.includes(symbol));
  const pooled = useTerminalStore((s) => s.researchPool.some((item) => item.symbol === symbol));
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
        aria-label={planning ? "移出明日观察" : "加入明日观察"}
        title={planning ? "移出明日观察 (P)" : "加入明日观察 (P)"}
        onClick={() => updateStockList("plan", symbol, name)}
      >
        <Plus size={14} />
        <span>
          {planning ? (
            <>
              已<span className={styles.longLabel}>在明日</span>观察
            </>
          ) : (
            "明日观察"
          )}
        </span>
        <kbd>P</kbd>
      </button>
      <button
        type="button"
        className="desk-button"
        disabled={disabled("pool") || pooled}
        aria-pressed={pooled}
        aria-label={pooled ? "已在研究池" : "加入研究池"}
        title={pooled ? "已在研究池" : "加入研究池 (R)"}
        onClick={() => updateStockList("pool", symbol, name)}
      >
        <FolderPlus size={14} />
        <span>
          {pooled ? (
            <>
              已<span className={styles.longLabel}>在研究</span>
              <span className={styles.shortLabel}>入</span>池
            </>
          ) : (
            "研究池"
          )}
        </span>
        <kbd>R</kbd>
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
  const canAccessUsMarket = useContext(UsMarketAccessContext);
  const symbol = useTerminalStore((s) => s.quickViewSymbol ?? "");
  const queue = useTerminalStore((s) => s.quickViewQueue);
  const title = useTerminalStore((s) => s.quickViewQueueTitle);
  const index = useTerminalStore((s) => s.quickViewIndex);
  const step = useTerminalStore((s) => s.stepQuickView);
  const close = useTerminalStore((s) => s.closeQuickView);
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
      void updateStockList(key === "w" ? "watch" : key === "p" ? "plan" : "pool", symbol, name);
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
            个股研究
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
        {!hidden && <PreviewActions symbol={symbol} name={name} />}
        <button type="button" className="desk-button" onClick={() => quad(symbol, undefined, true)}>
          <Grid2X2 size={14} />
          四股同看<kbd>Q</kbd>
        </button>
        {canAccessUsMarket && (
          <Link
            className="desk-button"
            href={"/us/stocks?zone=world&cn=" + encodeURIComponent(symbol)}
            onClick={close}
            aria-label="跨市场关联"
          >
            <ArrowUpRight size={13} />
            <span>
              跨市场<span className={styles.longLabel}>关联</span>
            </span>
          </Link>
        )}
      </footer>
    </PreviewFrame>
  );
}

const Research = dynamic(() => import("@/components/research/DatedResearch").then((m) => m.DatedResearch), {
  ssr: false,
});

function HistoricalStock({ day }: { day: string }) {
  const symbol = useTerminalStore((s) => s.quickViewSymbol ?? "");
  const queue = useTerminalStore((s) => s.quickViewQueue);
  const index = useTerminalStore((s) => s.quickViewIndex);
  const step = useTerminalStore((s) => s.stepQuickView);
  const close = useTerminalStore((s) => s.closeQuickView);
  const source = useTerminalStore((s) => s.activeView);
  const params = new URLSearchParams({ symbol, day, cutoff: "1" });
  if (source === "theme" || source === "screener") params.set("source", source);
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
        <Dialog.Title className="sr-only">
          {queue[index]?.name || symbol.slice(0, 6)} 历史快览 {day}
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
        <Link
          className="desk-button ml-auto"
          onClick={close}
          href={"/replay?" + new URLSearchParams({ focus: symbol, day, cutoff: "1" })}
        >
          当日回放
        </Link>
        <Link className="desk-button !text-optic" href={"/research?" + params} onClick={close}>
          当日研究
        </Link>
        <Dialog.Close className={styles.close} aria-label="关闭快览">
          <X size={18} />
        </Dialog.Close>
      </PreviewHeading>
      <div className="min-h-0 flex-1 overflow-auto rounded-xl">
        <Research key={symbol + day} symbol={symbol} day={day} preview />
      </div>
    </PreviewFrame>
  );
}

export function StockQuickViewModal() {
  const day = useTerminalStore((s) => s.quickViewDay);
  return day ? <HistoricalStock day={day} /> : <CurrentStock />;
}

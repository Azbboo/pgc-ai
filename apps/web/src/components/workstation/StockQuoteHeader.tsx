"use client";

import { observedAmount, periodWords, quoteChange } from "@/lib/klineHelpers";
import { chartTick } from "@/lib/domesticQuote";
import { useSymbolSwipe } from "@/hooks/useSymbolSwipe";
import { useQuoteClock } from "@/hooks/useQuoteClock";

import Link from "next/link";
import { activeMainline } from "@/stores/mainline";
import { lineResearch, mainlineQuestion } from "./mainlineModel";
import { stockIntent } from "@/lib/stockIntents";
import { ArrowLeft, Bell, ChevronDown, Plus, Sparkles, Star } from "lucide-react";
import { useState } from "react";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { api } from "@/lib/api";
import { PrecisionNumber } from "@/components/ui/PrecisionNumber";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { VIEW_LABELS } from "@/lib/routes";
import { useTerminalStore, useAuthStore, useRealtimeTickStore } from "@/stores/useTerminalStore";
import type { UniversalKlineResponse } from "@/types/terminal";
import styles from "./ChartDesk.module.css";

type Props = {
  data: UniversalKlineResponse | null;
  symbol: string;
  selecting: boolean;
  onAskAgent: (question: string) => void;
};

function tone(value?: number) {
  return !value || !Number.isFinite(value) ? "text-ink1" : value > 0 ? "text-up" : "text-down";
}

function asAmount(value?: number) {
  return value != null && Number.isFinite(value) && value >= 0 ? `${fmtPrice(value)}亿` : "--";
}

function QuoteMetrics({ data }: { data: UniversalKlineResponse | null }) {
  const q = data && data.quote.price > 0 ? data.quote : null;
  const words = periodWords(data?.period);
  const { unit } = words;
  const recent = data?.bars.slice(-5) ?? [];
  const average =
    q && recent.length === 5 && recent.every((b) => observedAmount(b) !== undefined)
      ? recent.reduce((sum, bar) => sum + bar.turnoverYi, 0) / recent.length
      : undefined;
  const amplitude =
    q && q.prevClose > 0 && q.low > 0 && q.high >= q.low ? ((q.high - q.low) / q.prevClose) * 100 : undefined;

  function relative(label: string, value?: number) {
    const valid = value != null && value > 0 && Number.isFinite(value);
    const color = valid && q && q.prevClose > 0 ? tone(value - q.prevClose) : "";
    return (
      <div>
        <dt>{label}</dt>
        <dd className={color}>{valid ? fmtPrice(value) : "--"}</dd>
      </div>
    );
  }

  return (
    <dl className={styles.metrics}>
      {relative(words.open, q?.open)}
      {relative("最高", q?.high)}
      <div>
        <dt>{words.amount}</dt>
        <dd>{asAmount(observedAmount(q))}</dd>
      </div>
      <div title="最高价与最低价之差占前收价的比例">
        <dt>振幅</dt>
        <dd>{fmtPct(amplitude, 2, false)}</dd>
      </div>
      {relative(words.previous, q?.prevClose)}
      {relative("最低", q?.low)}
      <div title={`近五${unit}的平均成交额，含本${unit}`}>
        <dt className="tabular-nums">5{unit}均额</dt>
        <dd>{asAmount(average)}</dd>
      </div>
      <div title="本期成交量与前五期平均成交量的比值，缺少成交量时留空">
        <dt>量比</dt>
        <dd>{q?.volMult != null && q.volMult >= 0 ? fmtPrice(q.volMult) : "--"}</dd>
      </div>
    </dl>
  );
}

export function StockQuoteHeader({ data, symbol, onAskAgent, selecting }: Props) {
  const mainline = useTerminalStore(activeMainline);
  const previous = useTerminalStore((s) => s.previousView);
  const goBack = useTerminalStore((s) => s.returnToPreviousView);
  const accessToken = useAuthStore((s) => s.accessToken);
  const watch = useTerminalStore((s) => s.watchlistItems.some((item) => item.symbol === symbol));
  const restricted = useTerminalStore((s) => s.hideResearch || s.privacyMode);
  const hideSymbols = useTerminalStore((s) => s.hideSymbols);
  const klinePeriod = useTerminalStore((s) => s.klinePeriod);
  const klineAdjustMode = useTerminalStore((s) => s.klineAdjustMode);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const gate = useGuestAuthGate();
  const single = useTerminalStore((s) => s.chartLayoutMode === "single" && !s.pickMode && !s.showRiskSandbox);
  const swipe = useSymbolSwipe(
    symbol,
    (direction) => {
      const state = useTerminalStore.getState();
      if (state.activeSymbol !== symbol || state.hideSymbols || state.quickViewSymbol) return;
      const rows = Array.from(
        document.querySelectorAll<HTMLButtonElement>(
          '.pgc-watch aside[aria-label="个股列表"] button[data-stock-symbol]:enabled'
        )
      );
      const index = rows.findIndex((row) => row.dataset.stockSymbol === symbol);
      if (index < 0 || rows.length < 2) {
        state.pushToast({ title: "请先在股票列表中选择一只可切换的股票", tone: "info" });
        return;
      }
      rows[(index + direction + rows.length) % rows.length].click();
    },
    single && !selecting
  );
  const now = useQuoteClock();
  const currentTick = chartTick(
    symbol,
    data,
    useRealtimeTickStore((s) => s.liveTicks[symbol]),
    now
  );
  const flash = useRealtimeTickStore((s) => (currentTick ? s.tickFlash[symbol] : undefined));
  const [expanded, setExpanded] = useState(false);
  const [busy, setBusy] = useState(false);
  const q = data && data.quote.price > 0 ? data.quote : null;
  const price = currentTick?.price ?? q?.price;
  const pct = currentTick ? currentTick.pct_chg : quoteChange(q);
  const words = periodWords(data?.period);
  const change = q && price && q.prevClose > 0 ? price - q.prevClose : undefined;
  const code = data?.code || symbol.split(".")[0];
  const name = data?.name || code;
  const quoteContextKey = `${symbol}|${data?.latest_trade_date ?? ""}|${data?.period ?? klinePeriod}|${data?.adjust_mode ?? klineAdjustMode}`;

  const updateWatchlist = async () => {
    if (!accessToken) return gate("登录后可同步和管理你的自选股");
    setBusy(true);
    try {
      const res = watch
        ? await api.removeWatchlist(accessToken, symbol)
        : await api.addWatchlist(accessToken, symbol, "主线核心");
      if (useAuthStore.getState().accessToken !== accessToken) return;
      useTerminalStore.getState().setWatchlist(res.groups, res.items);
      pushToast({ title: name + (watch ? " 已移出自选" : " 已加入自选"), tone: "success" });
    } catch {
      pushToast({ title: "未能更新自选，请稍后再试", tone: "danger" });
    } finally {
      setBusy(false);
    }
  };

  const openTools = (tab: "rules" | "copilot") => {
    if (restricted) {
      useTerminalStore.getState().setSettingsModalOpen(true);
      return;
    }
    if (tab === "copilot" && !accessToken) {
      gate("登录后即可使用个股诊断与复盘助手");
      return;
    }
    const store = useTerminalStore.getState();
    if (store.rightPaneCollapsed) store.toggleRightPane();
    store.setRightTab(tab);
    store.setMobileWatchPane("assistant");
    if (tab === "copilot")
      onAskAgent(
        mainline
          ? mainlineQuestion(mainline)
          : `请帮我全面诊断 ${name} 当前的均线、量价、筹码分布与低吸买卖点`
      );
  };

  const watchLabel = watch ? "移出自选" : "加入自选";

  return (
    <header className={styles.header} {...swipe}>
      {previous && previous !== "watch" && (
        <button
          type="button"
          onClick={goBack}
          className="mb-2 flex items-center gap-1 text-xs text-ink2 hover:text-optic"
        >
          <ArrowLeft size={14} />
          返回{VIEW_LABELS[previous]}
        </button>
      )}
      <div className={styles.quote}>
        <div className={styles.identity}>
          <h1 title={name}>{name}</h1>
          {name !== code && <span className="font-mono-num text-ink2">{code}</span>}
          {mainline ? (
            <Link
              className={styles.industry + " !text-optic"}
              title={mainline.day + " · " + mainline.name}
              href={lineResearch(mainline)}
            >
              {mainline.name} ↗
            </Link>
          ) : (
            data?.industry && (
              <span className={styles.industry} title={data.industry}>
                {data.industry}
              </span>
            )
          )}
          <button
            type="button"
            title={watchLabel}
            aria-label={watchLabel}
            disabled={busy}
            className={styles.star}
            onClick={() => void updateWatchlist()}
          >
            <Star size={17} className={watch ? "fill-gold text-gold" : ""} />
          </button>
        </div>
        <div className={styles.actions}>
          <button
            type="button"
            title="AI 诊股"
            aria-label="AI 诊股"
            className={`desk-button ${styles.diagnose}`}
            onClick={() => openTools("copilot")}
          >
            <Sparkles size={15} />
            <span>AI 诊股</span>
          </button>
          <button
            type="button"
            title="设提醒"
            aria-label="设提醒"
            onClick={() => openTools("rules")}
            className="desk-button"
          >
            <Bell size={14} />
            <span>提醒</span>
          </button>
          <button
            type="button"
            title="制定交易预案"
            aria-label="制定交易预案"
            className="desk-button"
            onClick={() => stockIntent("plan", symbol)}
          >
            <Plus size={14} />
            <span>计划</span>
          </button>
        </div>
      </div>
      <div className={styles.summary} data-expanded={expanded}>
        <div className={`font-mono-num ${styles.price} ${tone(pct ?? undefined)}`}>
          <strong className="relative inline-block">
            <PrecisionNumber
              value={price}
              mode="price"
              digits={2}
              masked={hideSymbols}
              contextKey={quoteContextKey}
            />
            {flash && !hideSymbols && (
              <span
                key={flash.seq}
                aria-hidden="true"
                className={`pointer-events-none absolute inset-0 rounded-subtle ${
                  flash.dir === "up" ? "tick-flash-up" : "tick-flash-down"
                }`}
              />
            )}
          </strong>
          <div>
            <span className={tone(change)} title={hideSymbols ? undefined : "较" + words.previous + "涨跌额"}>
              {change !== undefined && change > 0 ? "+" : ""}
              {fmtPrice(change)}
            </span>
            <span
              className={styles.percent}
              title={
                hideSymbols
                  ? undefined
                  : currentTick?.synced_at
                    ? currentTick.synced_at.slice(11, 16) + " 同步的盘中快照"
                    : "较" + words.previous + "涨跌幅"
              }
            >
              {words.change && <small className="mr-1 text-ink2">{words.change}</small>}
              <PrecisionNumber
                value={pct}
                mode="pct"
                digits={2}
                showPlus
                masked={hideSymbols}
                contextKey={quoteContextKey}
              />
            </span>
          </div>
          <button
            className={styles.expandMetrics}
            type="button"
            aria-expanded={expanded}
            aria-label={expanded ? "收起行情明细" : "展开行情明细"}
            onClick={() => setExpanded((value) => !value)}
          >
            明细
            <ChevronDown size={15} aria-hidden />
          </button>
        </div>
        <QuoteMetrics data={data} />
      </div>
    </header>
  );
}

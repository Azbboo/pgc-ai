"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import {
  ColorType,
  CrosshairMode,
  createChart,
  type IChartApi,
  type ISeriesApi,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import { Eye, EyeOff, FastForward, History, Pause, Play, Shuffle, X } from "lucide-react";
import { ChartSkeleton } from "@/components/shared/SkeletonLoader";
import { api } from "@/lib/api";
import { fmtPct, fmtPrice, safeDiv } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { DrillPackPayload, UniversalKlineBar } from "@/types/terminal";
import { KlineDrillSidebar } from "./KlineDrillSidebar";
import {
  DRILL_INIT_CASH,
  gradeTraderRank,
  isOneWordLimitDown,
  isOneWordLimitUp,
  syntheticTimeAt,
  type DrillEquityPoint,
  type DrillTradeRecord,
} from "./klineDrillUtils";

/** K-Line Time-Machine A-Share T+1 Blind Trading Drill Room (K 线时光机 · 盲盒练盘室). */
export function KlineDrillModal() {
  const open = useTerminalStore((s) => s.drillModalOpen);
  const drillMode = useTerminalStore((s) => s.drillMode);
  const drillSymbol = useTerminalStore((s) => s.drillSymbol);
  const activeSymbol = useTerminalStore((s) => s.activeSymbol);
  const closeDrillModal = useTerminalStore((s) => s.closeDrillModal);
  const openFullWatch = useTerminalStore((s) => s.openFullWatch);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [pack, setPack] = useState<DrillPackPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [blindMode, setBlindMode] = useState(true);
  const [curIdx, setCurIdx] = useState(0);
  const [autoPlay, setAutoPlay] = useState(false);
  const [speedMs, setSpeedMs] = useState<700 | 350>(700);

  const [cash, setCash] = useState(DRILL_INIT_CASH);
  const [sharesSellable, setSharesSellable] = useState(0);
  const [sharesBoughtToday, setSharesBoughtToday] = useState(0);
  const [avgCost, setAvgCost] = useState(0);
  const [trades, setTrades] = useState<DrillTradeRecord[]>([]);
  const [equityCurve, setEquityCurve] = useState<DrillEquityPoint[]>([]);
  const [finished, setFinished] = useState(false);

  const chartHostRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const ma5Ref = useRef<ISeriesApi<"Line"> | null>(null);
  const ma10Ref = useRef<ISeriesApi<"Line"> | null>(null);
  const ma20Ref = useRef<ISeriesApi<"Line"> | null>(null);
  const volRef = useRef<ISeriesApi<"Histogram"> | null>(null);

  const loadPack = useCallback(
    async (mode: "random" | "target", sym?: string | null) => {
      setLoading(true);
      setAutoPlay(false);
      try {
        const res = await api.stockDrillPack({ mode, symbol: sym });
        setPack(res);
        setBlindMode(mode === "random");
        setCurIdx(res.start_idx);
        setCash(DRILL_INIT_CASH);
        setSharesSellable(0);
        setSharesBoughtToday(0);
        setAvgCost(0);
        setTrades([]);
        setEquityCurve([{ idx: res.start_idx, eqPct: 0, bhPct: 0 }]);
        setFinished(false);
      } catch (err) {
        pushToast({ title: "加载练盘数据失败", description: String(err), tone: "danger" });
      } finally {
        setLoading(false);
      }
    },
    [pushToast]
  );

  useEffect(() => {
    if (!open) {
      setAutoPlay(false);
      return;
    }
    void loadPack(drillMode, drillSymbol);
  }, [open, drillMode, drillSymbol, loadPack]);

  const visibleBars = useMemo(() => (pack?.bars ?? []).slice(0, curIdx + 1), [pack, curIdx]);
  const curBar = visibleBars.length > 0 ? visibleBars[visibleBars.length - 1] : null;
  const startRefPrice =
    pack && pack.bars[Math.max(0, pack.start_idx - 1)]
      ? pack.bars[Math.max(0, pack.start_idx - 1)].c
      : 1;
  const totalShares = sharesSellable + sharesBoughtToday;
  const curPrice = curBar?.c ?? 0;
  const totalEquity = cash + totalShares * curPrice;
  const totalRetPct = safeDiv(totalEquity - DRILL_INIT_CASH, DRILL_INIT_CASH, 0) * 100;
  const holdingPnlPct =
    totalShares > 0 && avgCost > 0 ? safeDiv(curPrice - avgCost, avgCost, 0) * 100 : 0;
  const posRatioPct = safeDiv(totalShares * curPrice, Math.max(totalEquity, 1), 0) * 100;
  const stepDoneCount = pack ? Math.max(0, curIdx - pack.start_idx) : 0;
  const totalSteps = pack ? Math.max(1, pack.total_bars - 1 - pack.start_idx) : 1;

  const perfStats = useMemo(() => {
    let peak = 1;
    let maxDd = 0;
    for (const pt of equityCurve) {
      const eq = 1 + pt.eqPct / 100;
      if (eq > peak) peak = eq;
      const dd = safeDiv(peak - eq, Math.max(peak, 1e-6), 0) * 100;
      if (dd > maxDd) maxDd = dd;
    }
    const sells = trades.filter((t) => t.side === "SELL" && t.pnlPct !== undefined);
    const wins = sells.filter((t) => (t.pnlPct ?? 0) > 0).length;
    const winRate = sells.length > 0 ? (wins / sells.length) * 100 : null;
    return { maxDd: Number(maxDd.toFixed(2)), sellsCount: sells.length, winRate };
  }, [equityCurve, trades]);

  const stepNext = useCallback(() => {
    if (!pack || finished) return;
    if (curIdx >= pack.total_bars - 1) {
      setAutoPlay(false);
      setFinished(true);
      setBlindMode(false);
      return;
    }
    const nextIdx = curIdx + 1;
    const nextBar = pack.bars[nextIdx];
    const nextSellable = sharesSellable + sharesBoughtToday;
    setSharesSellable(nextSellable);
    setSharesBoughtToday(0);
    setCurIdx(nextIdx);

    const nextEq = cash + nextSellable * nextBar.c;
    const eqPct = Number((safeDiv(nextEq - DRILL_INIT_CASH, DRILL_INIT_CASH, 0) * 100).toFixed(2));
    const bhPct = Number(
      (safeDiv(nextBar.c - startRefPrice, Math.max(startRefPrice, 0.01), 0) * 100).toFixed(2)
    );
    setEquityCurve((prev) => [...prev, { idx: nextIdx, eqPct, bhPct }]);

    if (nextIdx >= pack.total_bars - 1) {
      setAutoPlay(false);
      setFinished(true);
      setBlindMode(false);
    }
  }, [pack, finished, curIdx, sharesSellable, sharesBoughtToday, cash, startRefPrice]);

  useEffect(() => {
    if (!autoPlay || finished || !open) return;
    const id = window.setInterval(() => stepNext(), speedMs);
    return () => window.clearInterval(id);
  }, [autoPlay, finished, open, speedMs, stepNext]);

  const handleBuy = useCallback(
    (fraction: number) => {
      if (!pack || !curBar || finished) return;
      if (isOneWordLimitUp(curBar, pack.board_limit_pct)) {
        pushToast({
          title: "一字涨停板买不进",
          description: "真实 A 股一字封死无量买盘，无法按收盘价成交",
          tone: "warn",
        });
        return;
      }
      const budget = cash * fraction;
      const feeFactor = 1.0003;
      const lots = Math.floor(budget / (curBar.c * 100 * feeFactor));
      const qty = lots * 100;
      if (qty <= 0) {
        pushToast({ title: "可用现金不足买入 1 手 (100股)", tone: "warn" });
        return;
      }
      const cost = qty * curBar.c * feeFactor;
      const prevVal = totalShares * avgCost;
      const newTotal = totalShares + qty;
      const newAvg = safeDiv(prevVal + qty * curBar.c, newTotal, curBar.c);

      setCash((c) => Math.max(0, c - cost));
      setSharesBoughtToday((s) => s + qty);
      setAvgCost(newAvg);
      setTrades((prev) => [
        ...prev,
        { idx: curIdx, dayLabel: `D+${stepDoneCount}`, side: "BUY", price: curBar.c, shares: qty },
      ]);
      pushToast({
        title: `模拟买入 ${lots} 手 @ ${fmtPrice(curBar.c)}`,
        description: "T+1 规则：今日买入筹码将于下一交易日解锁可卖",
        tone: "success",
      });
    },
    [pack, curBar, finished, cash, totalShares, avgCost, curIdx, stepDoneCount, pushToast]
  );

  const handleSell = useCallback(
    (fraction: number) => {
      if (!pack || !curBar || finished) return;
      if (totalShares <= 0) {
        pushToast({ title: "当前空仓，无可卖筹码", tone: "info" });
        return;
      }
      if (sharesSellable <= 0) {
        pushToast({
          title: "A 股 T+1 卖出锁定",
          description: "今日新买入的筹码须按「下一交易日」后方可卖出",
          tone: "warn",
        });
        return;
      }
      if (isOneWordLimitDown(curBar, pack.board_limit_pct)) {
        pushToast({
          title: "一字跌停核按钮卖不出",
          description: "真实实盘一字跌停板封死流动性，无法卖出",
          tone: "danger",
        });
        return;
      }

      const rawQty =
        fraction >= 0.99
          ? sharesSellable
          : Math.max(100, Math.floor((sharesSellable * fraction) / 100) * 100);
      const qty = Math.min(sharesSellable, rawQty);
      if (qty <= 0) return;

      const proceeds = qty * curBar.c * (1 - 0.0008);
      const pnlPct =
        avgCost > 0 ? Number((safeDiv(curBar.c - avgCost, avgCost, 0) * 100).toFixed(2)) : 0;

      setCash((c) => c + proceeds);
      setSharesSellable((s) => Math.max(0, s - qty));
      if (totalShares - qty <= 0) setAvgCost(0);
      setTrades((prev) => [
        ...prev,
        {
          idx: curIdx,
          dayLabel: `D+${stepDoneCount}`,
          side: "SELL",
          price: curBar.c,
          shares: qty,
          pnlPct,
        },
      ]);
      pushToast({
        title: `模拟卖出 ${Math.floor(qty / 100)} 手 @ ${fmtPrice(curBar.c)} (${fmtPct(pnlPct)})`,
        tone: pnlPct >= 0 ? "success" : "info",
      });
    },
    [pack, curBar, finished, totalShares, sharesSellable, avgCost, curIdx, stepDoneCount, pushToast]
  );

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName?.toUpperCase() || "";
      if (tag === "INPUT" || tag === "TEXTAREA") return;
      if (e.code === "Space" || e.key === "ArrowRight") {
        e.preventDefault();
        stepNext();
      } else if (e.key.toLowerCase() === "b") {
        e.preventDefault();
        handleBuy(0.5);
      } else if (e.key.toLowerCase() === "s") {
        e.preventDefault();
        handleSell(1);
      } else if (e.key.toLowerCase() === "p") {
        e.preventDefault();
        if (!finished) setAutoPlay((a) => !a);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, finished, stepNext, handleBuy, handleSell]);

  useEffect(() => {
    if (!open || !pack) return;
    const host = chartHostRef.current;
    if (!host) return;

    const isLight = opticTheme === "daylight";
    const chart = createChart(host, {
      width: host.clientWidth || 760,
      height: host.clientHeight || 420,
      layout: {
        background: { type: ColorType.Solid, color: isLight ? "#ffffff" : "#0b0f17" },
        textColor: isLight ? "#475569" : "#94a3b8",
        fontFamily: "'JetBrains Mono', monospace",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: isLight ? "rgba(15,23,42,0.045)" : "rgba(148,163,184,0.055)" },
        horzLines: { color: isLight ? "rgba(15,23,42,0.045)" : "rgba(148,163,184,0.055)" },
      },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: isLight ? "rgba(15,23,42,0.1)" : "rgba(148,163,184,0.12)" },
      timeScale: { borderColor: isLight ? "rgba(15,23,42,0.1)" : "rgba(148,163,184,0.12)" },
    });

    const candle = chart.addCandlestickSeries({
      upColor: isLight ? "#e11d48" : "#f23645",
      downColor: isLight ? "#059669" : "#089981",
      borderUpColor: isLight ? "#e11d48" : "#f23645",
      borderDownColor: isLight ? "#059669" : "#089981",
      wickUpColor: isLight ? "#e11d48" : "#f23645",
      wickDownColor: isLight ? "#059669" : "#089981",
    });
    candle.priceScale().applyOptions({ scaleMargins: { top: 0.08, bottom: 0.26 } });

    const ma5 = chart.addLineSeries({ color: "#38bdf8", lineWidth: 1, priceLineVisible: false });
    const ma10 = chart.addLineSeries({ color: "#f59e0b", lineWidth: 1, priceLineVisible: false });
    const ma20 = chart.addLineSeries({ color: "#c084fc", lineWidth: 1, priceLineVisible: false });
    const vol = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "sub",
      priceLineVisible: false,
    });
    chart.priceScale("sub").applyOptions({ scaleMargins: { top: 0.78, bottom: 0 } });

    chartRef.current = chart;
    candleRef.current = candle;
    ma5Ref.current = ma5;
    ma10Ref.current = ma10;
    ma20Ref.current = ma20;
    volRef.current = vol;

    const ro = new ResizeObserver(() => {
      if (host.clientWidth > 0 && host.clientHeight > 0) {
        chart.applyOptions({ width: host.clientWidth, height: host.clientHeight });
      }
    });
    ro.observe(host);

    return () => {
      ro.disconnect();
      candleRef.current = null;
      ma5Ref.current = null;
      ma10Ref.current = null;
      ma20Ref.current = null;
      volRef.current = null;
      chart.remove();
      chartRef.current = null;
    };
  }, [open, pack, opticTheme]);

  useEffect(() => {
    if (!pack || !candleRef.current || !ma5Ref.current || !ma10Ref.current || !ma20Ref.current || !volRef.current) {
      return;
    }
    const timeOf = (b: UniversalKlineBar, i: number) =>
      (blindMode ? syntheticTimeAt(i) : b.iso) as Time;

    candleRef.current.setData(
      visibleBars.map((b, i) => ({ time: timeOf(b, i), open: b.o, high: b.h, low: b.l, close: b.c }))
    );
    ma5Ref.current.setData(visibleBars.map((b, i) => ({ time: timeOf(b, i), value: b.ma5 })));
    ma10Ref.current.setData(visibleBars.map((b, i) => ({ time: timeOf(b, i), value: b.ma10 })));
    ma20Ref.current.setData(visibleBars.map((b, i) => ({ time: timeOf(b, i), value: b.ma20 })));
    volRef.current.setData(
      visibleBars.map((b, i) => ({
        time: timeOf(b, i),
        value: b.turnoverYi,
        color: b.c >= b.o ? "rgba(242,54,69,0.55)" : "rgba(8,153,129,0.55)",
      }))
    );

    const tvMarkers: SeriesMarker<Time>[] = trades
      .filter((t) => t.idx < visibleBars.length)
      .map((t) => ({
        time: timeOf(visibleBars[t.idx], t.idx),
        position: t.side === "BUY" ? "belowBar" : "aboveBar",
        shape: t.side === "BUY" ? "arrowUp" : "arrowDown",
        color: t.side === "BUY" ? "#f59e0b" : "#38bdf8",
        text:
          t.side === "BUY"
            ? "买"
            : `卖${t.pnlPct !== undefined ? (t.pnlPct >= 0 ? "+" : "") + t.pnlPct.toFixed(0) + "%" : ""}`,
      }));
    candleRef.current.setMarkers(tvMarkers);
    chartRef.current?.timeScale().fitContent();
  }, [pack, visibleBars, blindMode, trades]);

  const rankCard = useMemo(
    () => (pack ? gradeTraderRank(totalRetPct, pack.actual_buy_hold_pct, perfStats.maxDd) : null),
    [pack, totalRetPct, perfStats.maxDd]
  );

  return (
    <Dialog.Root
      open={open}
      onOpenChange={(v) => {
        if (!v) closeDrillModal();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm" />
        <Dialog.Content
          aria-describedby={undefined}
          className="glass-surface pgc-pop-in fixed inset-2.5 z-50 mx-auto flex max-w-[1440px] flex-col overflow-hidden rounded-2xl border border-line-strong shadow-2xl outline-none md:inset-5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-panel px-4 py-2.5">
            <div className="flex flex-wrap items-center gap-2.5">
              <span className="flex h-7 w-7 items-center justify-center rounded-lg border border-purpleWarn/50 bg-purpleWarn/15 text-purpleWarn">
                <History className="h-4 w-4" />
              </span>
              <Dialog.Title className="text-sm font-extrabold text-ink1">
                K 线时光机 · A 股 T+1 盲盒练盘室
              </Dialog.Title>
              {pack && (
                <>
                  <span className="rounded border border-gold/45 bg-gold/10 px-2 py-0.5 text-[10.5px] font-bold text-gold">
                    {blindMode ? "盲盒标的 · 隐藏真身" : `${pack.name} (${pack.code})`}
                  </span>
                  <span className="font-mono-num rounded bg-subtle px-1.5 py-0.5 text-[10.5px] text-ink2">
                    ±{pack.board_limit_pct}%板 · 进度 {stepDoneCount}/{totalSteps} 日
                  </span>
                  {!blindMode && (
                    <span className="rounded bg-up/15 px-1.5 py-0.5 text-[10.5px] font-semibold text-up">
                      {pack.difficulty_tag} · {pack.date_span}
                    </span>
                  )}
                </>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-1.5 text-xs">
              <button
                type="button"
                onClick={() => setBlindMode((b) => !b)}
                className="flex items-center gap-1 rounded-md border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 hover:border-optic/60"
              >
                {blindMode ? <Eye className="h-3.5 w-3.5 text-gold" /> : <EyeOff className="h-3.5 w-3.5 text-ink2" />}
                {blindMode ? "偷看真身" : "恢复盲盒"}
              </button>
              <button
                type="button"
                disabled={loading}
                onClick={() => void loadPack("random", null)}
                className="flex items-center gap-1 rounded-md border border-purpleWarn/50 bg-purpleWarn/15 px-2.5 py-1 text-[11px] font-semibold text-purpleWarn hover:bg-purpleWarn hover:text-slate-950"
              >
                <Shuffle className="h-3.5 w-3.5" />
                随机换一只妖股盲盒
              </button>
              <button
                type="button"
                disabled={loading}
                onClick={() => void loadPack("target", activeSymbol)}
                className="hidden items-center gap-1 rounded-md border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink2 hover:border-optic/60 hover:text-ink1 sm:flex"
              >
                练当前盯盘股
              </button>
              <button
                type="button"
                onClick={closeDrillModal}
                className="rounded-md border border-hairline p-1 text-ink2 hover:bg-subtle hover:text-ink1"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          <div className="grid min-h-0 flex-1 grid-cols-1 divide-y divide-hairline overflow-hidden lg:grid-cols-12 lg:divide-x lg:divide-y-0">
            <div className="flex min-h-[380px] flex-col overflow-hidden bg-app lg:col-span-8 xl:col-span-9">
              {curBar && (
                <div className="font-mono-num flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-rail px-3.5 py-1.5 text-xs">
                  <div className="flex flex-wrap items-center gap-3">
                    <span className="font-bold text-ink1">
                      {blindMode ? `模拟第 D+${stepDoneCount} 交易日` : curBar.iso}
                    </span>
                    <span className={`text-sm font-extrabold ${curBar.pctChg >= 0 ? "text-up" : "text-down"}`}>
                      {fmtPrice(curBar.c)} ({fmtPct(curBar.pctChg)})
                    </span>
                    <span className="text-[11px] text-ink2">开 {fmtPrice(curBar.o)}</span>
                    <span className="text-[11px] text-up">高 {fmtPrice(curBar.h)}</span>
                    <span className="text-[11px] text-down">低 {fmtPrice(curBar.l)}</span>
                    <span className="text-[11px] text-gold">量比 {curBar.vMult.toFixed(2)}x</span>
                  </div>
                  <div className="flex items-center gap-2 text-[10.5px]">
                    <span className="text-optic">MA5 {fmtPrice(curBar.ma5)}</span>
                    <span className="text-gold">MA10 {fmtPrice(curBar.ma10)}</span>
                    <span className="text-purpleWarn">MA20 {fmtPrice(curBar.ma20)}</span>
                  </div>
                </div>
              )}

              <div className="relative min-h-0 flex-1">
                {loading && !pack ? (
                  <div className="h-full p-3">
                    <ChartSkeleton heightClass="h-full min-h-[300px]" label="正在抽取真实历史 A 股波动窗口" />
                  </div>
                ) : (
                  <div ref={chartHostRef} className="h-full w-full" />
                )}
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-hairline bg-panel px-3.5 py-2.5 text-xs">
                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    disabled={finished || loading}
                    onClick={() => handleBuy(1 / 3)}
                    className="rounded-md border border-up/45 bg-up/15 px-2.5 py-1.5 font-semibold text-up transition-colors hover:bg-up hover:text-white disabled:opacity-40"
                  >
                    1/3 仓买
                  </button>
                  <button
                    type="button"
                    disabled={finished || loading}
                    onClick={() => handleBuy(0.5)}
                    title="快捷键 B"
                    className="rounded-md border border-up/60 bg-up/20 px-2.5 py-1.5 font-bold text-up transition-colors hover:bg-up hover:text-white disabled:opacity-40"
                  >
                    半仓买 (B)
                  </button>
                  <button
                    type="button"
                    disabled={finished || loading}
                    onClick={() => handleBuy(1)}
                    className="rounded-md bg-up px-3 py-1.5 font-bold text-white hover:opacity-90 disabled:opacity-40"
                  >
                    全仓梭哈
                  </button>
                  <span className="mx-1 h-5 w-px bg-hairline" />
                  <button
                    type="button"
                    disabled={finished || loading || sharesSellable <= 0}
                    onClick={() => handleSell(0.5)}
                    className="rounded-md border border-down/50 bg-down/15 px-2.5 py-1.5 font-semibold text-down transition-colors hover:bg-down hover:text-white disabled:opacity-35"
                  >
                    卖一半
                  </button>
                  <button
                    type="button"
                    disabled={finished || loading || sharesSellable <= 0}
                    onClick={() => handleSell(1)}
                    title="快捷键 S"
                    className="rounded-md bg-down px-3 py-1.5 font-bold text-white hover:opacity-90 disabled:opacity-35"
                  >
                    清仓止盈/止损 (S)
                  </button>
                </div>

                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={finished || loading}
                    onClick={() => setAutoPlay((a) => !a)}
                    title="自动播放 / 暂停 (P)"
                    className={`flex items-center gap-1 rounded-md border px-2.5 py-1.5 font-semibold transition-colors disabled:opacity-40 ${
                      autoPlay
                        ? "border-gold/60 bg-gold/20 text-gold"
                        : "border-hairline bg-subtle text-ink1 hover:border-optic/60"
                    }`}
                  >
                    {autoPlay ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                    {autoPlay ? "暂停" : "自动"}
                  </button>
                  <button
                    type="button"
                    onClick={() => setSpeedMs((s) => (s === 700 ? 350 : 700))}
                    className="font-mono-num rounded-md border border-hairline bg-subtle px-2 py-1.5 text-[11px] text-ink2 hover:text-ink1"
                    title="切换播放倍速"
                  >
                    {speedMs === 700 ? "1x" : "2x"}
                  </button>
                  <button
                    type="button"
                    disabled={finished || loading}
                    onClick={stepNext}
                    title="推进下一交易日 (空格 Space 或 →)"
                    className="flex items-center gap-1 rounded-md bg-optic px-3.5 py-1.5 font-bold text-slate-950 hover:opacity-90 disabled:opacity-40"
                  >
                    下一交易日
                    <FastForward className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            </div>

            <KlineDrillSidebar
              finished={finished}
              pack={pack}
              rankCard={rankCard}
              totalRetPct={totalRetPct}
              totalEquity={totalEquity}
              equityCurve={equityCurve}
              perfStats={perfStats}
              posRatioPct={posRatioPct}
              totalShares={totalShares}
              sharesSellable={sharesSellable}
              sharesBoughtToday={sharesBoughtToday}
              avgCost={avgCost}
              holdingPnlPct={holdingPnlPct}
              trades={trades}
              onNextRandom={() => void loadPack("random", null)}
              onOpenWatch={(sym) => {
                closeDrillModal();
                openFullWatch(sym);
              }}
            />
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

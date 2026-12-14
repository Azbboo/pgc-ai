"use client";

import { domesticQuote, quoteTitle } from "@/lib/domesticQuote";
import { useQuoteClock } from "@/hooks/useQuoteClock";
import { createPortal } from "react-dom";
import { useEffect, useMemo, useRef } from "react";
import { ChevronDown, ChevronUp, Radio } from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { getThemeColors } from "@/lib/themeColors";
import { useTerminalStore, useRealtimeTickStore } from "@/stores/useTerminalStore";

function MiniSparkline({ points, isUp }: { points: number[]; isUp: boolean }) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const pal = getThemeColors(opticTheme, colorScheme);
  const stroke = isUp ? pal.up : pal.down;
  if (points.length < 2) return null;
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = Math.max(max - min, 0.0001);
  const coords = points.map((v, i) => {
    const x = 1 + (i / Math.max(1, points.length - 1)) * 27;
    const y = 13 - ((v - min) / span) * 11;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  return (
    <svg width="29" height="15" viewBox="0 0 29 15" className="shrink-0">
      <polyline
        points={coords.join(" ")}
        fill="none"
        stroke={stroke}
        strokeWidth="1.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/**
 * Smart Persistent Mini Ticker Dock (底部智能迷你盯盘条):
 * - Auto-expanded (34px sleek bar) on non-watch pages (盘后复盘 / 选股入池 / 题材异动 / 连板梯队)
 * - Auto-collapsed into a subtle bottom-right pill on 「实盘看盘」 so it NEVER steals K-line height
 * - Shows Tomorrow Plan Picks + Core Watchlist with real-time tick flash, mini sparklines, click Quick-View & right-click menu
 */
export function MiniTickerDock({ host }: { host: HTMLDivElement | null }) {
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideResearch);
  const masked = useTerminalStore((s) => s.hideSymbols);
  const now = useQuoteClock();
  const activeView = useTerminalStore((s) => s.activeView);
  const activeSymbol = useTerminalStore((s) => s.activeSymbol);
  const miniDockOverride = useTerminalStore((s) => s.miniDockOverride);
  const setMiniDockOverride = useTerminalStore((s) => s.setMiniDockOverride);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const watchlistItems = useTerminalStore((s) => s.watchlistItems);
  const liveTicks = useRealtimeTickStore((s) => s.liveTicks);
  const tickFlash = useRealtimeTickStore((s) => s.tickFlash);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const focusMode = useTerminalStore((s) => s.focusMode);

  // Rolling sparkline buffer per symbol (last 16 live prices)
  const historyRef = useRef<Record<string, number[]>>({});

  const items = useMemo(() => {
    const seen = new Set<string>();
    const out: Array<{
      symbol: string;
      name: string;
      isPlan: boolean;
      price: number | null;
      pct: number | null;
      mark: ReturnType<typeof domesticQuote>;
    }> = [];

    if (masked) return out;
    const wlMap = new Map(watchlistItems.map((w) => [w.symbol.toUpperCase(), w]));

    for (const rawSym of hidden ? [] : sopPicks) {
      const sym = rawSym.toUpperCase();
      if (!sym || seen.has(sym)) continue;
      seen.add(sym);
      const wl = wlMap.get(sym);
      const mark = domesticQuote(
        sym,
        { day: wl?.quote_day, price: wl?.price, change: wl?.chg },
        liveTicks[sym],
        now
      );
      out.push({
        symbol: sym,
        name: wl?.name || sym.split(".")[0],
        isPlan: true,
        price: mark.price,
        pct: mark.change,
        mark,
      });
    }

    for (const w of watchlistItems) {
      const sym = w.symbol.toUpperCase();
      if (!sym || seen.has(sym)) continue;
      seen.add(sym);
      const mark = domesticQuote(
        sym,
        { day: w.quote_day, price: w.price, change: w.chg },
        liveTicks[sym],
        now
      );
      out.push({
        symbol: sym,
        name: w.name,
        isPlan: false,
        price: mark.price,
        pct: mark.change,
        mark,
      });
      if (out.length >= 12) break;
    }

    return out.slice(0, 12);
  }, [sopPicks, watchlistItems, liveTicks, hidden, masked, now]);

  useEffect(() => {
    const session = new Set(items.filter((it) => it.mark.current).map((it) => it.symbol + it.mark.day));
    for (const key of Object.keys(historyRef.current)) if (!session.has(key)) delete historyRef.current[key];
    for (const it of items) {
      if (!it.mark.current) continue;
      if (it.price === null || !Number.isFinite(it.price)) continue;
      const arr = historyRef.current[it.symbol + it.mark.day] ?? [];
      if (arr[arr.length - 1] !== it.price) {
        historyRef.current[it.symbol + it.mark.day] = [...arr.slice(-15), it.price];
      }
    }
  }, [items]);

  if (focusMode || items.length === 0) return null;

  const isExpanded =
    miniDockOverride === "expanded"
      ? true
      : miniDockOverride === "collapsed"
        ? false
        : activeView !== "watch";

  const upCount = items.filter((x) => x.pct != null && x.pct > 0).length;
  const dnCount = items.filter((x) => x.pct != null && x.pct < 0).length;

  const dockQueue = {
    title: "迷你盯盘条标的",
    items: items.map((x) => ({
      symbol: x.symbol,
      name: x.name,
      tag: x.isPlan ? "明日计划" : "自选核心",
    })),
  };

  if (!isExpanded) {
    const control = (
      <button
        type="button"
        onClick={() => setMiniDockOverride("expanded")}
        title="展开盯盘条，核对当前可见行情"
        className={
          "flex items-center gap-1.5 rounded-full bg-subtle px-3 py-1 text-[11px] font-semibold text-ink1 hover:text-optic " +
          (activeView === "watch" ? "" : "fixed right-3 bottom-3 z-20 hidden lg:flex")
        }
      >
        <Radio className="h-3 w-3 text-optic" />
        <span>盯盘条</span>
        <span className="font-mono-num text-[10px]">
          <b className="text-up">{upCount}涨</b>/<b className="text-down">{dnCount}跌</b>
        </span>
        <ChevronUp className="h-3 w-3 text-ink2" />
      </button>
    );
    return activeView === "watch" ? (host ? createPortal(control, host) : null) : control;
  }

  return (
    <div className="terminal-topbar sticky bottom-0 z-20 hidden lg:flex h-[34px] w-full shrink-0 items-center justify-between gap-2 border-t border-hairline px-2.5 text-[11px]">
      <div className="flex shrink-0 items-center gap-1.5 border-r border-hairline pr-2">
        <Radio className="h-3 w-3 text-up" />
        <span className="hidden font-bold text-ink1 sm:inline">盯盘条</span>
        <span className="font-mono-num text-[10px]">
          <b className="text-up">{upCount}涨</b>/<b className="text-down">{dnCount}跌</b>
        </span>
      </div>

      {/* Horizontally Scrollable Live Ticker Pills */}
      <div className="flex min-w-0 flex-1 items-center gap-1.5 overflow-x-auto py-0.5 [scrollbar-width:none]">
        {items.map((it) => {
          const flash = it.mark.current ? tickFlash[it.symbol] : undefined;
          const isUp = it.pct != null && it.pct > 0;
          const isActive = it.symbol === activeSymbol.toUpperCase();
          const pts = historyRef.current[it.symbol + it.mark.day] ?? [];
          return (
            <button
              key={it.symbol}
              title={quoteTitle(it.mark)}
              type="button"
              onClick={() => selectStock(it.symbol, true, dockQueue)}
              onContextMenu={(e) => {
                e.preventDefault();
                openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: it.symbol, name: it.name });
              }}
              className={`group flex shrink-0 items-center gap-1.5 rounded-md border px-2 py-0.5 transition-all duration-150 ${
                isActive
                  ? "border-optic/60 bg-optic/10 shadow-sm"
                  : "border-hairline bg-panel/80 hover:border-optic/55"
              } ${flash ? (flash.dir === "up" ? "tick-flash-up" : "tick-flash-down") : ""}`}
            >
              {it.isPlan && (
                <span className="rounded bg-gold/20 px-1 text-[9px] font-bold text-gold">计</span>
              )}
              <span className="font-semibold text-ink1 group-hover:text-optic">{it.name}</span>
              {it.mark.current && <MiniSparkline points={pts} isUp={isUp} />}
              <span className="font-mono-num text-[10px] text-ink2">{it.mark.stamp}</span>
              {it.price !== null && (
                <span className="font-mono-num text-[10.5px] text-ink2">{fmtPrice(it.price)}</span>
              )}
              <span
                className={`font-mono-num text-[10.5px] font-bold ${!it.pct ? "text-ink2" : isUp ? "text-up" : "text-down"}`}
              >
                {fmtPct(it.pct)}
              </span>
            </button>
          );
        })}
      </div>

      <button
        type="button"
        onClick={() => setMiniDockOverride("collapsed")}
        title="收起盯盘条"
        className="flex shrink-0 items-center gap-0.5 rounded px-1.5 py-0.5 text-[10px] text-ink2 hover:bg-subtle hover:text-ink1"
      >
        <span className="hidden md:inline">收起</span>
        <ChevronDown className="h-3 w-3" />
      </button>
    </div>
  );
}

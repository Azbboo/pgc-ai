"use client";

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
  if (points.length < 2) {
    // Subtle clean flat-to-trend hairline when only 1 tick is present
    const d = isUp ? "M1 12 L10 9 L19 10 L28 4" : "M1 4 L10 7 L19 6 L28 12";
    return (
      <svg width="29" height="15" viewBox="0 0 29 15" className="shrink-0 opacity-75">
        <path d={d} fill="none" stroke={stroke} strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    );
  }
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
export function MiniTickerDock() {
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
      pct: number;
    }> = [];

    const wlMap = new Map(watchlistItems.map((w) => [w.symbol.toUpperCase(), w]));

    for (const rawSym of sopPicks) {
      const sym = rawSym.toUpperCase();
      if (!sym || seen.has(sym)) continue;
      seen.add(sym);
      const wl = wlMap.get(sym);
      const tick = liveTicks[sym];
      out.push({
        symbol: sym,
        name: wl?.name || sym.split(".")[0],
        isPlan: true,
        price: tick?.price ?? wl?.price ?? null,
        pct: tick?.pct_chg ?? wl?.chg ?? 0,
      });
    }

    for (const w of watchlistItems) {
      const sym = w.symbol.toUpperCase();
      if (!sym || seen.has(sym)) continue;
      seen.add(sym);
      const tick = liveTicks[sym];
      out.push({
        symbol: sym,
        name: w.name,
        isPlan: false,
        price: tick?.price ?? w.price,
        pct: tick?.pct_chg ?? w.chg ?? 0,
      });
      if (out.length >= 12) break;
    }

    return out.slice(0, 12);
  }, [sopPicks, watchlistItems, liveTicks]);

  useEffect(() => {
    for (const it of items) {
      if (it.price === null || !Number.isFinite(it.price)) continue;
      const arr = historyRef.current[it.symbol] ?? [];
      if (arr[arr.length - 1] !== it.price) {
        historyRef.current[it.symbol] = [...arr.slice(-15), it.price];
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

  const upCount = items.filter((x) => x.pct > 0).length;
  const dnCount = items.filter((x) => x.pct < 0).length;

  const dockQueue = {
    title: "迷你盯盘条标的",
    items: items.map((x) => ({
      symbol: x.symbol,
      name: x.name,
      tag: x.isPlan ? "明日计划" : "自选核心",
    })),
  };

  if (!isExpanded) {
    return (
      <button
        type="button"
        onClick={() => setMiniDockOverride("expanded")}
        title="展开底部迷你盯盘条（查看明日计划与自选核心实时跳动）"
        className="glass-surface fixed bottom-14 right-3 z-30 flex items-center gap-1.5 rounded-full border border-line-strong px-3 py-1.5 text-[11px] font-semibold text-ink1 shadow-xl transition-all hover:border-optic/60 md:bottom-3"
      >
        <Radio className="h-3 w-3 animate-pulse text-up" />
        <span>盯盘条</span>
        <span className="font-mono-num text-[10px]">
          <b className="text-up">{upCount}涨</b>/<b className="text-down">{dnCount}跌</b>
        </span>
        <ChevronUp className="h-3 w-3 text-ink2" />
      </button>
    );
  }

  return (
    <div className="terminal-topbar sticky bottom-0 z-20 flex h-[34px] w-full shrink-0 items-center justify-between gap-2 border-t border-hairline px-2.5 text-[11px]">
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
          const flash = tickFlash[it.symbol];
          const isUp = it.pct >= 0;
          const isActive = it.symbol === activeSymbol.toUpperCase();
          const pts = historyRef.current[it.symbol] ?? [];
          return (
            <button
              key={it.symbol}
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
              } ${
                flash ? (flash.dir === "up" ? "tick-flash-up" : "tick-flash-down") : ""
              }`}
            >
              {it.isPlan && (
                <span className="rounded bg-gold/20 px-1 text-[9px] font-bold text-gold">计</span>
              )}
              <span className="font-semibold text-ink1 group-hover:text-optic">{it.name}</span>
              <MiniSparkline points={pts} isUp={isUp} />
              {it.price !== null && (
                <span className="font-mono-num text-[10.5px] text-ink2">{fmtPrice(it.price)}</span>
              )}
              <span
                className={`font-mono-num text-[10.5px] font-bold ${isUp ? "text-up" : "text-down"}`}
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
        title="收起迷你盯盘条为右下角小胶囊"
        className="flex shrink-0 items-center gap-0.5 rounded px-1.5 py-0.5 text-[10px] text-ink2 hover:bg-subtle hover:text-ink1"
      >
        <span className="hidden md:inline">收起</span>
        <ChevronDown className="h-3 w-3" />
      </button>
    </div>
  );
}

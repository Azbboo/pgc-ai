"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useChanOverlayQuery, useKlineQuery } from "@/hooks/useMarketQueries";
import { chartLinks, matchesChanPrices } from "@/lib/chanAnchors";
import { sanitizeAshareBars } from "@/lib/klineHelpers";
import type { ChanMeta, ChanChartAnchorItem } from "@/lib/chanApi";
import { getThemeColors } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { defaultChanLayers, useChanOverlayStore } from "@/stores/chanOverlayStore";
import { chanBarLocator, paintChanOverlay, prepareCanvas, type ChanHit } from "../workstation/chanCanvas";
import { tradeDay } from "../workstation/chanSyncHelpers";
import { useChanSync } from "../workstation/useChanSync";
import { ChanAnchorBar } from "./ChanAnchorBar";

export function ChanMiniChartCard({ symbol, context, anchors, onCloseDrawer }: {
  symbol: string;
  context?: ChanMeta;
  anchors?: ChanChartAnchorItem[];
  onCloseDrawer?: () => void;
}) {
  const meta: ChanMeta = context ?? { symbol, period: "day", adjustMode: "qfq" };
  const { period, adjustMode } = meta;
  const canvas = useRef<HTMLCanvasElement>(null);
  const hits = useRef<ChanHit[]>([]);
  const theme = useTerminalStore(s => s.opticTheme);
  const scheme = useTerminalStore(s => s.colorScheme);
  const candles = useKlineQuery(symbol, period, "6m", adjustMode);
  const overlay = useChanOverlayQuery(symbol, period, "6m", adjustMode, true);
  const data = overlay.data, chart = candles.data;
  const [hover, setHover] = useState<number | null>(null);
  const bars = useMemo(() => sanitizeAshareBars(chart?.bars ?? []), [chart]);
  const comparable = chart?.symbol === symbol && chart.period === period && chart.adjust_mode === adjustMode &&
    data?.symbol === symbol && data.period === period && data.adjust_mode === adjustMode &&
    chart.range === "6m" && data.range === "6m" && !!chart.latest_trade_date && !!data.latest_trade_date && bars.length > 0;
  const sameSeries = comparable && data.bar_count === chart.bars.length && bars.length === chart.bars.length &&
    chart.adj_applied === data.adj_applied && tradeDay(chart.latest_trade_date) === tradeDay(data.latest_trade_date) &&
    tradeDay(chart.latest_trade_date) === bars.at(-1)?.iso;
  const pricesMatch = useMemo(() => !!data && matchesChanPrices(data, bars), [data, bars]);
  const aligned = sameSeries && pricesMatch;
  const mismatch = sameSeries && !pricesMatch;
  const retry = useChanSync({
    mismatch: comparable && !aligned, priceMismatch: mismatch, mini: true, refetch: overlay.refetch, symbol, period, range: "6m",
    adjust: adjustMode, count: chart?.bars.length ?? 0, latest: chart?.latest_trade_date, adjusted: chart?.adj_applied, bars,
  });
  const bar = !aligned || hover == null ? null : bars[hover];
  const signal = bar && data?.signals.find(s => s.anchor_date === bar.iso);
  const { links, changed } = aligned ? chartLinks(data, meta, anchors) : { links: [], changed: false };
  const current = { symbol, period, adjustMode, adjApplied: aligned ? data.adj_applied : undefined };
  const unit = period === "week" ? "周线" : period === "month" ? "月线" : "日线";

  useEffect(() => {
    const el = canvas.current;
    if (!el || !aligned || !data) return;
    const pal = getThemeColors(theme, scheme);
    const locate = chanBarLocator(bars, data.strokes);
    const low = Math.min(...bars.map(b => b.l)), high = Math.max(...bars.map(b => b.h));
    const span = Math.max(.01, high - low);
    function draw() {
      if (!el || !data) return;
      const width = el.clientWidth, height = el.clientHeight;
      const ctx = prepareCanvas(el, width, height);
      if (!ctx || width < 1) return;
      const stride = width / bars.length;
      const x = (date: string, sourceIndex?: number) => (locate(date, sourceIndex) + .5) * stride;
      const y = (price: number) => 20 + (high - price) / span * (height - 40);
      ctx.fillStyle = pal.chartBg;
      ctx.fillRect(0, 0, width, height);
      const body = Math.max(1, Math.min(9, stride * .68));
      for (const b of bars) {
        const center = x(b.iso);
        ctx.fillStyle = b.c >= b.o ? pal.upRgba(.72) : pal.downRgba(.72);
        ctx.fillRect(center - .5, y(b.h), 1, Math.max(1, y(b.l) - y(b.h)));
        ctx.fillRect(center - body/2, y(Math.max(b.o, b.c)), body, Math.max(1, Math.abs(y(b.c)-y(b.o))));
      }
      hits.current = paintChanOverlay(ctx, { data, pal, x, y, plotW: width, maxY: height, chartHeight: height,
        mini: true, layers: defaultChanLayers });
      if (bar) {
        ctx.fillStyle = pal.crosshair;
        ctx.fillRect(x(bar.iso), 0, 1, height);
        ctx.fillRect(0, y(bar.c), width, 1);
      }
    }
    draw();
    const observer = new ResizeObserver(draw);
    observer.observe(el);
    return () => observer.disconnect();
  }, [theme, scheme, aligned, bars, data, bar]);

  function expand() {
    const desk = useTerminalStore.getState();
    const state = useChanOverlayStore.getState();
    const anchor = links?.find(a => a.kind === "pivot") ?? links?.[0];
    if (anchor) state.focusChanAnchor({ ...current, ...anchor }, { navigate: true });
    else {
      desk.openFullWatch(symbol, { layoutMode: "single" });
      desk.setKlinePeriod(period);
      desk.setKlineAdjustMode(adjustMode);
      state.toggleChanManual(true);
      state.setAiChanContext(current);
    }
    onCloseDrawer?.();
  }
  return <section aria-label="缠论小图" className="min-w-0 space-y-1 rounded-xl border border-line-strong p-2">
    <header className="flex items-center justify-between text-xs text-ink1">
      <strong>缠论结构 · {unit}</strong>
      <span>{chart?.adj_applied ? "前复权" : adjustMode === "none" ? "不复权" : "暂用原价"}</span>
    </header>
    {aligned ? (
      <canvas ref={canvas} aria-label={unit + "缠论结构"} className="block h-44 w-full rounded-lg"
        onPointerMove={e => {
          const rect = e.currentTarget.getBoundingClientRect();
          const x = e.clientX - rect.left, y = e.clientY - rect.top;
          const badge = hits.current.find(h => Math.abs(h.x-x) <= h.width/2 && Math.abs(h.y-y) <= 9);
          if (badge) setHover(bars.findIndex(b => b.iso === badge.signal.anchor_date));
          else if (rect.width > 0) setHover(Math.min(bars.length-1, Math.max(0, Math.floor(x / rect.width * bars.length))));
        }} onPointerLeave={() => setHover(null)} />
    ) : <div className="grid h-44 place-items-center text-xs text-ink2">
      {retry ? <div>行情口径暂未对齐 <button type="button" className="desk-button" onClick={retry}>重试</button></div>
        : mismatch ? "正在核对最新行情" : candles.isPending || overlay.isPending ? "正在核对行情" : "暂无同周期行情"}
    </div>}
    <div className="font-mono-num min-h-5 text-[11px] leading-5 text-ink1">
      {bar ? `${bar.iso}　收盘 ${bar.c.toFixed(2)}${signal ? "　" + signal.label_cn + " · " + signal.invalidation_cn : ""}`
        : aligned ? data?.summary_cn : null}
    </div>
    {changed && <p className="text-[11px] text-ink2">行情口径或区间已变化，定位以当前图表为准</p>}
    <ChanAnchorBar meta={current} anchors={links} onOpen={onCloseDrawer ?? (() => {})} />
    {!mismatch && <button type="button" className="desk-button w-full justify-center bg-subtle text-ink1" onClick={expand}>
      在看盘图展开缠论 ↗
    </button>}
  </section>;
}

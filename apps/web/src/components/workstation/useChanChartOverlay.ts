"use client";

import { useEffect, useMemo, useRef, useState, type RefObject } from "react";
import type { IChartApi, ISeriesApi, Logical } from "lightweight-charts";
import type { KlinePeriod, KlineRange, OpticTheme, SubIndicator, UniversalKlineBar } from "@/types/terminal";
import { useChanOverlayQuery } from "@/hooks/useMarketQueries";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { useChanOverlayStore } from "@/stores/chanOverlayStore";
import { getThemeColors, type ThemePalette } from "@/lib/themeColors";
import { matchesChanPrices, resolveChanFocus } from "@/lib/chanAnchors";
import { tradeDay } from "./chanSyncHelpers";
import { useChanSync } from "./useChanSync";
import { chanBarLocator, paintChanOverlay, prepareCanvas, type ChanHit } from "./chanCanvas";

type Line = ISeriesApi<"Line">;
export type ChanLayerProps = {
  chart: RefObject<IChartApi | null>;
  candle: RefObject<ISeriesApi<"Candlestick"> | null>;
  averages: RefObject<Record<string, Line> | null>;
  bands: RefObject<Record<string, Line> | null>;
  repaint: RefObject<(() => void) | null>;
  symbolKey: string;
  period: KlinePeriod;
  bars: UniversalKlineBar[];
  rawBarCount: number;
  rawLatestDate?: string;
  klineRange?: KlineRange;
  opticTheme: OpticTheme;
  subIndicator: SubIndicator;
  structureKey: string;
  adjusted?: boolean;
  legendInset?: number;
};

export function chanLineColors(pal: ThemePalette, soft: boolean): Record<string, string> {
  const axis = pal.axisText.slice(1).match(/../g)?.map(hex => parseInt(hex, 16));
  return {
    ma5: soft ? pal.opticRgba(.36) : pal.optic,
    ma10: soft ? pal.goldRgba(.36) : pal.gold,
    ma20: soft ? pal.purpleRgba(.36) : pal.purple,
    ma60: soft && axis?.length === 3 ? `rgba(${axis.join(", ")}, 0.35)` : pal.axisText,
    bU: pal.purpleRgba(soft ? .32 : .7),
    bL: pal.purpleRgba(soft ? .32 : .7),
  };
}

export function useChanChartOverlay(props: ChanLayerProps, active?: string) {
  const { chart, candle, averages, bands, repaint, symbolKey, period, bars, opticTheme, subIndicator, structureKey, adjusted } = props;
  const { legendInset } = props;
  const canvas = useRef<HTMLCanvasElement>(null);
  const range = useTerminalStore(s => props.klineRange ?? s.klineRange);
  const adjust = useTerminalStore(s => s.klineAdjustMode);
  const scheme = useTerminalStore(s => s.colorScheme);
  const layers = useChanOverlayStore(s => s.layers);
  const target = useChanOverlayStore(s => s.focusTarget);
  const { data, isError, refetch } = useChanOverlayQuery(symbolKey, period, range, adjust, true);
  const [hits, setHits] = useState<ChanHit[]>([]);
  const hover = useRef(active);
  const latest = props.rawLatestDate ?? bars.at(-1)?.iso;
  const sameSeries = data && data.symbol === symbolKey && data.period === period && data.adjust_mode === adjust &&
    data.range === range && data.bar_count === props.rawBarCount &&
    tradeDay(data.latest_trade_date) === tradeDay(latest) &&
    (adjusted == null || adjusted === data.adj_applied);
  const pricesMatch = useMemo(() => !!data && matchesChanPrices(data, bars), [data, bars]);
  const match = sameSeries && pricesMatch;
  const previous = useRef({ bars, match });
  const retry = useChanSync({
    mismatch: !!data && !match, priceMismatch: sameSeries && !pricesMatch, error: isError, refetch,
    symbol: symbolKey, period, range, adjust, count: props.rawBarCount, latest, adjusted, bars,
  });
  const requested = target?.symbol === symbolKey && target.period === period && target.adjust === adjust ? target : null;
  const noFocus = match && requested && !resolveChanFocus(data, requested);
  const mounted = useRef({ generation: 0 });
  useEffect(() => {
    const lifecycle = mounted.current;
    const id = ++lifecycle.generation;
    return () => {
      // Strict mode remounts the effect synchronously. Do not discard its new focus.
      if (requested) queueMicrotask(() => {
        if (lifecycle.generation === id && useChanOverlayStore.getState().focusTarget === requested)
          useChanOverlayStore.setState({ focusTarget: null });
      });
    };
  }, [requested]);
  useEffect(() => {
    if (previous.current.match && !match) {
      // A hidden canvas retains its pixels. Clear them before the next aligned frame.
      if (canvas.current) canvas.current.width = 0;
      setHits([]);
    }
    if (previous.current.bars !== bars && previous.current.match && match) void refetch();
    previous.current = { bars, match };
  }, [bars, match, refetch]);

  useEffect(() => {
    hover.current = active;
    repaint.current?.();
  }, [active, repaint]);

  useEffect(() => {
    const lines = { ...averages.current, ...bands.current };
    const current = chart.current;
    const stillMounted = () => chart.current === current;
    const pal = getThemeColors(opticTheme, scheme);
    const apply = (soft: boolean) => {
      const colors = chanLineColors(pal, soft);
      for (const [key, line] of Object.entries(lines)) line.applyOptions({ color: colors[key] });
    };
    apply(true);
    return () => { if (stillMounted()) apply(false); };
  }, [averages, bands, chart, opticTheme, scheme, structureKey]);

  useEffect(() => {
    const el = canvas.current, series = candle.current, view = chart.current;
    if (!el || !view || !series || !match || !data || !bars.length) return;
    const scale = view.timeScale();
    const pal = getThemeColors(opticTheme, scheme);
    const first = bars[0].iso;
    const locate = chanBarLocator(bars, data.strokes);
    const x = (date: string, source?: number) => scale.logicalToCoordinate(locate(date, source) as Logical) ?? -1;
    const y = (price: number) => series.priceToCoordinate(price) ?? -1;
    if (requested && requested.endDate < first && range !== "all") {
      useTerminalStore.getState().setKlineRange("all");
      return;
    }
    const focus = resolveChanFocus(data, requested);
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const start = performance.now();
    let frame = 0;
    const before = scale.getVisibleLogicalRange();
    const a = focus ? Math.max(0, locate(focus.startDate)) : 0;
    const b = focus ? locate(focus.endDate) : 0;
    const half = Math.max(18, (b-a)/2 + 8);
    const center = (a+b)/2;
    const readout = subIndicator === "macd" ? el.parentElement?.querySelector("[data-chan-readout]") : null;
    const draw = () => {
      const width = el.clientWidth, height = el.clientHeight;
      const label = readout?.getBoundingClientRect();
      const rect = label && el.getBoundingClientRect();
      const readoutBounds = label && rect ? { right: label.right - rect.left, bottom: label.bottom - rect.top } : undefined;
      const ctx = prepareCanvas(el, width, height);
      if (!ctx || width < 1 || height < 1) return;
      const chartHeight = height - scale.height();
      const phase = (performance.now() - start) / 2500;
      const hits = paintChanOverlay(ctx, {
        data, layers, pal, x, y, legendInset, readoutBounds, plotW: scale.width(), chartHeight, maxY: Math.round(chartHeight * .73),
        macd: subIndicator === "macd", active: hover.current, focus: phase < 1 ? focus : undefined,
        pulse: reduced ? .5 : (1 + Math.cos(phase * Math.PI * 6)) / 2,
      });
      setHits(prev => prev.length === hits.length && hits.every((h,i) =>
        prev[i].x === h.x && prev[i].y === h.y && prev[i].signal === h.signal) ? prev : hits);
    };
    const animate = () => {
      const elapsed = performance.now() - start;
      if (focus && before) {
        const progress = reduced ? 1 : 1 - (1 - Math.min(1, elapsed / 260)) ** 3;
        scale.setVisibleLogicalRange({
          from: before.from + (center - half - before.from) * progress,
          to: before.to + (center + half - before.to) * progress,
        });
        if (progress < 1) frame = requestAnimationFrame(animate);
        else if (!reduced) frame = requestAnimationFrame(pulse);
      }
      draw();
    };
    function pulse() {
      draw();
      if (performance.now() - start < 2500) frame = requestAnimationFrame(pulse);
    }
    repaint.current = draw;
    frame = requestAnimationFrame(animate);
    const timer = focus ? window.setTimeout(() => {
      if (useChanOverlayStore.getState().focusTarget?.id === focus.id) useChanOverlayStore.setState({ focusTarget: null });
    }, 2500) : null;
    return () => {
      if (timer) window.clearTimeout(timer);
      cancelAnimationFrame(frame);
      repaint.current = null;
    };
  }, [chart, candle, bars, data, match, layers, requested, range, opticTheme, scheme,
    structureKey, subIndicator, repaint, legendInset]);
  const note = data && !match ? retry ? "行情口径暂未对齐" : "正在核对最新行情" :
    isError ? "缠论结构暂时无法加载" : noFocus ? "该位置与当前行情不符，已取消定位" :
    match && !data?.strokes.length ? data?.summary_cn : data?.watch_note_cn;
  return { canvas, hits: match ? hits : [], match, note, retry, important: !!(retry || noFocus) };
}

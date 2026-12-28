"use client";

import { ChanInteractiveLayer } from "./ChanInteractiveLayer";
import { planLines } from "./planLines";
import { amountPoint, pricePoint, createKlineSeries, sameBarHistory } from "./klineSeries";
import { resolveEffectiveKlineBars } from "./liveChartBars";
import { computeTdSequential } from "./tdSequential";
import { markChartDisposed, useRangeMeasure } from "./useRangeMeasure";
import { RangeMeasureHud } from "./RangeMeasureHud";
import type { RangeMeasureResult } from "./rangeMeasureCalc";
import { useEffect, useLayoutEffect, useMemo, useRef } from "react";
import { LineStyle, type IChartApi, type IPriceLine, type ISeriesApi, type SeriesMarker, type Time } from "lightweight-charts";
import dynamic from "next/dynamic";
import type { TacticalLayerData } from "./useTacticalChart";
import { watchScene } from "@/stores/watchScenes";
import { registerViewport } from "@/stores/studyViewport";
import { RangeOverlay, type Selection } from "./RangeStudy";
import { paintChartOverlay } from "./chartOverlay";
import { initialBarWindow, sanitizeAshareBars } from "@/lib/klineHelpers";
import { getThemeColors } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type {
  IntradayBarPoint,
  KlineMarkerItem,
  KlinePeriod,
  KlineRange,
  LiveTick,
  OpticTheme,
  SubIndicator,
  UniversalKlineBar,
} from "@/types/terminal";

const TradingLayer = dynamic(() => import("./TradingLayer").then((m) => m.TradingLayer), { ssr: false });
const EMPTY_MARKERS: KlineMarkerItem[] = [];

interface Props {
  symbol?: string;
  period: KlinePeriod;
  klineRange?: KlineRange;
  bars: UniversalKlineBar[];
  intradayBars?: IntradayBarPoint[];
  prevClose: number;
  chipBins: Array<{ price: number; weight: number }>;
  showMA: boolean;
  showBoll: boolean;
  showChip: boolean;
  showTd9?: boolean;
  measureMode?: boolean;
  onMeasureModeChange?: (active: boolean) => void;
  subIndicator: SubIndicator;
  trigPrice: number;
  stopPrice: number;
  targetPrice?: number;
  showRiskSandbox?: boolean;
  markers?: KlineMarkerItem[];
  showMarkers?: boolean;
  readout?: React.ReactNode;
  onHoverBar?: (bar: UniversalKlineBar | null) => void;
  onSelectMarker?: (marker: KlineMarkerItem) => void;
  pickMode: "trig" | "stop" | null;
  opticTheme: OpticTheme;
  liveTick?: LiveTick;
  compact?: boolean;
  planLevels?: import("./tacticalModel").TacticalLevels;
  journalLayer?: TacticalLayerData;
  snapshotPrice?: number;
  adjustmentHint?: React.ReactNode;
  mainChart?: boolean;
  adjusted?: boolean;
  legendInset?: number;
  selection?: Selection;
  chartHandleRef?: React.MutableRefObject<{ takeScreenshot: () => HTMLCanvasElement | null; getVisibleRange: () => { from: number; to: number } | null } | null>;
  onMeasureChange?: (result: RangeMeasureResult | null) => void;
  onPickPrice: (mode: "trig" | "stop", price: number) => void;
}

/** Pro Financial Chart supporting Multi-Period Day/Week/Month K-Line + Live Incremental Update + MA/BOLL/Volume/MACD/Chip/DNA Markers/Risk Sandbox. */
export function ProKlineChart({
  symbol = "",
  period,
  bars,
  chipBins,
  showMA,
  showBoll,
  showChip,
  showTd9 = false,
  measureMode = false,
  onMeasureModeChange,
  subIndicator,
  trigPrice,
  stopPrice,
  targetPrice = 0,
  showRiskSandbox = false,
  markers = EMPTY_MARKERS,
  showMarkers = false,
  onSelectMarker,
  onHoverBar,
  readout,
  pickMode,
  opticTheme,
  liveTick,
  journalLayer, planLevels,
  snapshotPrice,
  adjustmentHint,
  selection,
  mainChart, adjusted, klineRange,
  legendInset,
  compact, chartHandleRef, onMeasureChange,
  onPickPrice,
}: Props) {
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const showChan = useTerminalStore(s => (mainChart || compact) && s.showChan);
  const chanPaint = useRef<(() => void) | null>(null);
  const hostRef = useRef<HTMLDivElement | null>(null);
  const overlayRef = useRef<HTMLCanvasElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const macdHistRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const difRef = useRef<ISeriesApi<"Line"> | null>(null);
  const deaRef = useRef<ISeriesApi<"Line"> | null>(null);
  const maRefs = useRef<{
    ma5: ISeriesApi<"Line">;
    ma10: ISeriesApi<"Line">;
    ma20: ISeriesApi<"Line">;
    ma60: ISeriesApi<"Line">;
  } | null>(null);
  const bollRefs = useRef<{
    bU: ISeriesApi<"Line">;
    bL: ISeriesApi<"Line">;
  } | null>(null);
  const priceLinesRef = useRef<IPriceLine[]>([]);
  const appliedBarsRef = useRef<UniversalKlineBar[]>([]);
  const onHoverRef = useRef(onHoverBar);
  onHoverRef.current = onHoverBar;

  const pickModeRef = useRef(pickMode);
  const measureModeRef = useRef(measureMode);
  const onPickRef = useRef(onPickPrice);
  const markersRef = useRef(markers);
  const onSelectMarkerRef = useRef(onSelectMarker);

  pickModeRef.current = pickMode;
  measureModeRef.current = measureMode;
  onPickRef.current = onPickPrice;
  markersRef.current = markers;
  onSelectMarkerRef.current = onSelectMarker;

  const cleanBars = useMemo(() => sanitizeAshareBars(bars), [bars]);
  const lastPalette = useRef({ opticTheme, colorScheme });
  const symbolKey = symbol.trim().toUpperCase();
  const effectivePeriod = period === "intraday" ? "day" : period;
  const plotted = useMemo(() => resolveEffectiveKlineBars(cleanBars, symbolKey, liveTick), [cleanBars, symbolKey, liveTick]);
  const tdPoints = useMemo(() => (showTd9 ? computeTdSequential(plotted) : []), [showTd9, plotted]);
  const places = useTerminalStore((s) => s.places);
  const position = useTerminalStore((s) =>
    mainChart || compact
      ? [watchScene(s), s.chartLayoutMode, symbolKey, effectivePeriod, s.klineRange, s.klineAdjustMode].join("/")
      : ""
  );
  const structureKey = `${position}|${symbolKey}|${effectivePeriod}|${showMA}|${showBoll}|${subIndicator}|${opticTheme}|${colorScheme}|${cleanBars.length > 0 ? "1" : "0"}`;
  const measure = useRangeMeasure({
    hostRef, chartRef, bars: plotted, period: effectivePeriod,
    resetKey: `${symbolKey}|${effectivePeriod}|${klineRange ?? ""}|${adjusted ?? ""}`,
    chartKey: structureKey, measureMode, disabled: Boolean(selection || pickMode),
    onExitMode: () => onMeasureModeChange?.(false),
  });
  useEffect(() => { onMeasureChange?.(measure.result); }, [measure.result, onMeasureChange]);

  const range = useRef(selection),
    paintRange = useRef<(() => void) | null>(null);
  range.current = selection;
  const refreshLayer = useRef<(() => void) | null>(null);
  const suppressCanvasRiskBand = !!(journalLayer?.drafting || journalLayer?.source);
  const options = {
    showRiskSandbox, suppressCanvasRiskBand, trigPrice, stopPrice, targetPrice,
    showChip, chipBins, bars: plotted, showTd9, tdPoints,
    measure: measure.visual, legendInset,
  };
  const overlay = useRef(options);
  overlay.current = options;
  const drawChipOverlay = () => {
    const width = chartRef.current?.timeScale().width();
    if (width && Number.isFinite(width) && width > 0) hostRef.current?.style.setProperty("--plot-width", width + "px");
    refreshLayer.current?.();
    paintRange.current?.();
    chanPaint.current?.();
    paintChartOverlay(
      overlayRef.current,
      candleRef.current,
      hostRef.current,
      chartRef.current,
      volRef.current ?? macdHistRef.current,
      subIndicator === "vol",
      getThemeColors(opticTheme, colorScheme),
      overlay.current
    );
  };

  // Build chart structure ONLY when symbol/period/indicators/theme/empty-state changes
  useLayoutEffect(() => {
    const host = hostRef.current;
    if (!host || cleanBars.length === 0) return;

    const pal = getThemeColors(opticTheme, colorScheme);
    const { chart, stopType, candle, averages, bands, volume, hist, dif, dea } = createKlineSeries(
      host,
      pal,
      cleanBars,
      showMA,
      showBoll,
      subIndicator
    );
    chartRef.current = chart;
    if (chartHandleRef) chartHandleRef.current = { takeScreenshot: () => { try { return chart.takeScreenshot(); } catch { return null; } }, getVisibleRange: () => chart.timeScale().getVisibleLogicalRange() };
    candleRef.current = candle;
    maRefs.current = averages;
    bollRefs.current = bands;
    volRef.current = volume;
    macdHistRef.current = hist;
    difRef.current = dif;
    deaRef.current = dea;
    appliedBarsRef.current = cleanBars;

    const resetRange = () =>
      chart.timeScale().setVisibleLogicalRange(initialBarWindow(appliedBarsRef.current.length, host.clientWidth));
    const applyRange = () => {
      const saved = places.chart(position, appliedBarsRef.current);
      if (saved) chart.timeScale().setVisibleLogicalRange(saved);
      else resetRange();
    };
    applyRange();
    const previous = lastPalette.current;
    lastPalette.current = { opticTheme, colorScheme };
    if (mainChart && (previous.opticTheme !== opticTheme || previous.colorScheme !== colorScheme)) {
      // The v4 chart otherwise defers its first paint to a later frame. Flush the
      // pending series synchronously on palette changes and release the bitmap.
      const bitmap = chart.takeScreenshot();
      bitmap.width = 0;
    }
    const release =
      mainChart && period === "day" && symbolKey && useTerminalStore.getState().chartLayoutMode === "single"
        ? registerViewport(symbolKey, chart)
        : null;
    const onDouble = () => {
      if (!range.current && !measureModeRef.current) resetRange();
    };
    host.addEventListener("dblclick", onDouble);
    chart.subscribeCrosshairMove(({ time, logical }) => {
      if (onHoverRef.current) {
        onHoverRef.current(time && logical !== undefined ? (appliedBarsRef.current[logical] ?? null) : null);
      }
    });

    chart.subscribeClick((param) => {
      if (range.current) return;
      const mode = pickModeRef.current;
      if (mode && param.point) {
        if (param.point.y > (host.clientHeight - 26) * 0.73) return;
        const px = candle.coordinateToPrice(param.point.y);
        if (px !== null && Number.isFinite(px) && px > 0) {
          onPickRef.current(mode, Number(px.toFixed(2)));
        }
        return;
      }
      if (measureModeRef.current) return;
      if (param.time && onSelectMarkerRef.current && markersRef.current.length > 0) {
        const clickedDate = String(param.time);
        const hit = markersRef.current.find((m) => m.date === clickedDate);
        if (hit) onSelectMarkerRef.current(hit);
      }
    });

    let frame = 0;
    const scheduleOverlay = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(drawChipOverlay);
    };
    chart.timeScale().subscribeVisibleLogicalRangeChange(scheduleOverlay);
    const onScale = (e: PointerEvent) => {
      if (e.buttons && (refreshLayer.current || chanPaint.current) && !(e.target instanceof HTMLButtonElement)) scheduleOverlay();
    };
    host.addEventListener("pointermove", onScale);
    host.addEventListener("pointerup", scheduleOverlay);
    host.addEventListener("wheel", scheduleOverlay, { passive: true });
    let needsRange = host.clientWidth === 0;

    const ro = new ResizeObserver(() => {
      if (host.clientWidth > 0 && host.clientHeight > 0) {
        chart.applyOptions({ width: host.clientWidth, height: host.clientHeight });
        if (needsRange) {
          applyRange();
          needsRange = false;
        }
        scheduleOverlay();
      }
    });
    ro.observe(host);
    scheduleOverlay();

    return () => {
      if (!needsRange) places.saveChart(position, appliedBarsRef.current, chart.timeScale().getVisibleLogicalRange());
      chart.timeScale().unsubscribeVisibleLogicalRangeChange(scheduleOverlay);
      release?.();
      host.removeEventListener("dblclick", onDouble);
      host.removeEventListener("pointermove", onScale);
      host.removeEventListener("pointerup", scheduleOverlay);
      host.removeEventListener("wheel", scheduleOverlay);
      cancelAnimationFrame(frame);
      ro.disconnect();
      priceLinesRef.current = [];
      candleRef.current = null;
      volRef.current = null;
      macdHistRef.current = null;
      difRef.current = null;
      deaRef.current = null;
      maRefs.current = null;
      bollRefs.current = null;
      appliedBarsRef.current = [];
      stopType();
      markChartDisposed(chart);
      if (chartHandleRef) chartHandleRef.current = null;
      chartRef.current = null;
      chart.remove();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [structureKey, places]);

  // Incrementally update tail bar(s) or reset data when range changes, preserving zoom/pan
  useEffect(() => {
    const candle = candleRef.current;
    const chart = chartRef.current;
    if (!candle || !chart || cleanBars.length === 0) return;

    const prev = appliedBarsRef.current;
    if (prev === cleanBars) return;

    const pal = getThemeColors(opticTheme, colorScheme);
    const sameFirst = prev.length > 0 && prev[0].iso === cleanBars[0].iso;
    const isIncremental =
      sameFirst &&
      cleanBars.length >= prev.length &&
      cleanBars.length - prev.length <= 2 &&
      prev[prev.length - 1]?.iso === cleanBars[prev.length - 1]?.iso &&
      sameBarHistory(prev, cleanBars);

    if (isIncremental) {
      const startIdx = Math.max(0, prev.length - 1);
      for (let i = startIdx; i < cleanBars.length; i++) {
        const b = cleanBars[i];
        const t = b.iso as Time;
        candle.update({ time: t, open: b.o, high: b.h, low: b.l, close: b.c });
        maRefs.current?.ma5.update(pricePoint(t, b.ma5));
        maRefs.current?.ma10.update(pricePoint(t, b.ma10));
        maRefs.current?.ma20.update(pricePoint(t, b.ma20));
        maRefs.current?.ma60.update(pricePoint(t, b.ma60));
        bollRefs.current?.bU.update(pricePoint(t, b.bollU));
        bollRefs.current?.bL.update(pricePoint(t, b.bollL));
        volRef.current?.update(amountPoint(b, pal));
        macdHistRef.current?.update({
          time: t,
          value: b.macd,
          color: b.macd >= 0 ? pal.upRgba(0.75) : pal.downRgba(0.75),
        });
        difRef.current?.update({ time: t, value: b.dif });
        deaRef.current?.update({ time: t, value: b.dea });
      }
      appliedBarsRef.current = cleanBars;
      return;
    }

    places.saveChart(position, prev, chart.timeScale().getVisibleLogicalRange());
    candle.setData(cleanBars.map((b) => ({ time: b.iso as Time, open: b.o, high: b.h, low: b.l, close: b.c })));
    maRefs.current?.ma5.setData(cleanBars.map((b) => pricePoint(b.iso as Time, b.ma5)));
    maRefs.current?.ma10.setData(cleanBars.map((b) => pricePoint(b.iso as Time, b.ma10)));
    maRefs.current?.ma20.setData(cleanBars.map((b) => pricePoint(b.iso as Time, b.ma20)));
    maRefs.current?.ma60.setData(cleanBars.map((b) => pricePoint(b.iso as Time, b.ma60)));
    bollRefs.current?.bU.setData(cleanBars.map((b) => pricePoint(b.iso as Time, b.bollU)));
    bollRefs.current?.bL.setData(cleanBars.map((b) => pricePoint(b.iso as Time, b.bollL)));
    volRef.current?.setData(cleanBars.map((bar) => amountPoint(bar, pal)));
    macdHistRef.current?.setData(
      cleanBars.map((b) => ({
        time: b.iso as Time,
        value: b.macd,
        color: b.macd >= 0 ? pal.upRgba(0.75) : pal.downRgba(0.75),
      }))
    );
    difRef.current?.setData(cleanBars.map((b) => ({ time: b.iso as Time, value: b.dif })));
    deaRef.current?.setData(cleanBars.map((b) => ({ time: b.iso as Time, value: b.dea })));
    appliedBarsRef.current = cleanBars;
    chart
      .timeScale()
      .setVisibleLogicalRange(
        places.chart(position, cleanBars) ?? initialBarWindow(cleanBars.length, hostRef.current?.clientWidth ?? 0)
      );
  }, [cleanBars, opticTheme, colorScheme, places, position]);

  useEffect(() => {
    const last = plotted.at(-1);
    if (last) candleRef.current?.update({ time: last.iso as Time, open: last.o, high: last.h, low: last.l, close: last.c });
  }, [plotted, structureKey]);

  useEffect(() => {
    const candle = candleRef.current;
    if (!candle) return;
    for (const pl of priceLinesRef.current) candle.removePriceLine(pl);
    priceLinesRef.current = [];

    const pal = getThemeColors(opticTheme, colorScheme);
    const levels = planLevels ? planLines(planLevels, pal) : [
      [trigPrice, pal.gold, showRiskSandbox ? "进场" : "低吸", LineStyle.Dashed],
      [stopPrice, pal.down, "止损", LineStyle.Dotted],
      [showRiskSandbox ? targetPrice : 0, pal.up, "目标", LineStyle.Dashed],
    ] as const;
    for (const [price, color, title, lineStyle] of levels) {
      if (price > 0 && Number.isFinite(price)) {
        priceLinesRef.current.push(
          candle.createPriceLine({
            price,
            color,
            title,
            lineStyle,
            lineWidth: 1,
            axisLabelVisible: true,
          })
        );
      }
    }

    if (effectivePeriod === "day" && showMarkers && markers.length > 0) {
      const barDateSet = new Set(cleanBars.map((b) => b.iso));
      const tvMarkers: SeriesMarker<Time>[] = markers
        .filter((m) => barDateSet.has(m.date))
        .map((m) => {
          if (m.kind === "lhb_buy") {
            return { time: m.date as Time, position: "belowBar", shape: "arrowUp", color: pal.gold, size: 0.65 };
          }
          if (m.kind === "lhb_sell") {
            return { time: m.date as Time, position: "aboveBar", shape: "arrowDown", color: pal.purple, size: 0.65 };
          }
          if (m.kind === "zb") {
            return { time: m.date as Time, position: "aboveBar", shape: "square", color: pal.down, size: 0.65 };
          }
          return { time: m.date as Time, position: "aboveBar", shape: "circle", color: pal.up, size: 0.65 };
        });
      candle.setMarkers(tvMarkers);
    } else {
      candle.setMarkers([]);
    }

    const raf = window.requestAnimationFrame(drawChipOverlay);
    return () => window.cancelAnimationFrame(raf);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    structureKey, effectivePeriod, planLevels, cleanBars, plotted,
    trigPrice, stopPrice, targetPrice, showRiskSandbox, suppressCanvasRiskBand,
    showChip, chipBins, showTd9, tdPoints, measure.visual, legendInset,
    showMarkers, markers, opticTheme, colorScheme,
  ]);

  return (
    <div
      ref={hostRef}
      className={`relative h-full w-full overflow-hidden ${pickMode ? "cursor-crosshair ring-1 ring-inset ring-gold" : measureMode ? "cursor-crosshair touch-none" : ""}`}
    >
      {readout}
      <canvas ref={overlayRef} className="pointer-events-none absolute inset-0 z-10 h-full w-full" />
      <RangeMeasureHud mode={measureMode} result={measure.result} anchorIso={measure.anchorIso} onClear={measure.clear} />
      {selection && <RangeOverlay host={hostRef} chart={chartRef} bars={cleanBars} selection={selection} paint={paintRange} />}
      {showChan && period !== "intraday" && cleanBars.length > 0 && (
        <ChanInteractiveLayer key={structureKey} chart={chartRef} candle={candleRef}
          averages={maRefs} bands={bollRefs} repaint={chanPaint} bars={plotted} symbolKey={symbolKey}
          rawBarCount={bars.length} rawLatestDate={bars.at(-1)?.iso?.slice(0, 10)}
          {...{ structureKey, period, klineRange, subIndicator, opticTheme, adjusted, legendInset }} />
      )}
      {adjustmentHint}
      {journalLayer && (
        <TradingLayer
          key={symbolKey}
          symbol={symbolKey}
          host={hostRef}
          candle={candleRef}
          chart={chartRef}
          refresh={refreshLayer}
          bars={cleanBars}
          records={journalLayer}
          legendInset={legendInset}
          livePrice={liveTick?.price ?? snapshotPrice ?? null}
        />
      )}
      {pickMode && (
        <div className="pointer-events-none absolute bottom-7 left-3 z-20 rounded border border-gold/60 bg-panel px-2 py-0.5 text-[11px] font-semibold text-gold">
          点选{pickMode === "trig" ? "低吸" : "止损"}价位，核对后可开启提醒。Esc 取消
        </div>
      )}
    </div>
  );
}

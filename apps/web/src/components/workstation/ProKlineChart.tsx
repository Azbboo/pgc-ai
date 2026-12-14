"use client";

import { followChartType } from "@/lib/chartType";
import { useEffect, useMemo, useRef } from "react";
import {
  ColorType,
  CrosshairMode,
  createChart,
  LineStyle,
  type IChartApi, type IPriceLine, type ISeriesApi, type SeriesMarker, type Time,
} from "lightweight-charts";
import dynamic from "next/dynamic";
import { watchScene } from "@/stores/watchScenes";
import {registerViewport} from "@/stores/studyViewport";
import {RangeOverlay,type Selection} from "./RangeStudy";
import { paintChartOverlay } from "./chartOverlay";
import { initialBarWindow, observedAmount, sanitizeAshareBars } from "@/lib/klineHelpers";
import { getThemeColors } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type {
  IntradayBarPoint,
  KlineMarkerItem,
  KlinePeriod,
  LiveTick,
  OpticTheme,
  SubIndicator,
  UniversalKlineBar,
} from "@/types/terminal";

const TradingLayer = dynamic(() => import("./TradingLayer").then(m => m.TradingLayer), { ssr:false });
function pricePoint(time: Time, value: number) {
  return Number.isFinite(value) && value > 0 ? {time,value} : {time};
}

function amountPoint(bar: UniversalKlineBar, pal: ReturnType<typeof getThemeColors>) {
  const time = bar.iso as Time;
  const value = observedAmount(bar);
  if (value === undefined) return {time};
  const expanded = bar.vMult != null && bar.vMult >= 1.5 && bar.vMult <= 3;
  const color = expanded ? pal.goldRgba(.85) : bar.c >= bar.o ? pal.upRgba(.7) : pal.downRgba(.7);
  return {time, value, color};
}

const EMPTY_MARKERS: KlineMarkerItem[] = [];

interface Props {
  symbol?: string;
  period: KlinePeriod;
  bars: UniversalKlineBar[];
  intradayBars?: IntradayBarPoint[];
  prevClose: number;
  chipBins: Array<{ price: number; weight: number }>;
  showMA: boolean;
  showBoll: boolean;
  showChip: boolean;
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
  journalLayer?: boolean;
  mainChart?:boolean;selection?:Selection;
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
  journalLayer,selection,mainChart,compact,
  onPickPrice,
}: Props) {
  const colorScheme = useTerminalStore((s) => s.colorScheme);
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
  const onPickRef = useRef(onPickPrice);
  const markersRef = useRef(markers);
  const onSelectMarkerRef = useRef(onSelectMarker);

  pickModeRef.current = pickMode;
  onPickRef.current = onPickPrice;
  markersRef.current = markers;
  onSelectMarkerRef.current = onSelectMarker;

  const cleanBars = useMemo(() => sanitizeAshareBars(bars), [bars]);
  const symbolKey = symbol.trim().toUpperCase();
  const effectivePeriod = period === "intraday" ? "day" : period;
  const places = useTerminalStore(s=>s.places);
  const position = useTerminalStore(s => mainChart || compact
    ? [watchScene(s),s.chartLayoutMode,symbolKey,effectivePeriod,s.klineRange,s.klineAdjustMode].join("/") : "");
  const structureKey = `${position}|${symbolKey}|${effectivePeriod}|${showMA}|${showBoll}|${subIndicator}|${opticTheme}|${colorScheme}|${cleanBars.length > 0 ? "1" : "0"}`;

  const range=useRef(selection),paintRange=useRef<(()=>void)|null>(null);
  range.current=selection;
  const refreshLayer = useRef<(() => void)|null>(null);
  const overlay = useRef({ showRiskSandbox, trigPrice, stopPrice, targetPrice, showChip, chipBins });
  overlay.current = { showRiskSandbox, trigPrice, stopPrice, targetPrice, showChip, chipBins };
  const drawChipOverlay = () => {
    refreshLayer.current?.();paintRange.current?.();
    paintChartOverlay(
    overlayRef.current, candleRef.current, hostRef.current,
    chartRef.current, volRef.current ?? macdHistRef.current, subIndicator === "vol",
    getThemeColors(opticTheme, colorScheme), overlay.current
    );
  };

  // Build chart structure ONLY when symbol/period/indicators/theme/empty-state changes
  useEffect(() => {
    const host = hostRef.current;
    if (!host || cleanBars.length === 0) return;

    const pal = getThemeColors(opticTheme, colorScheme);
    const width = Math.max(160, host.clientWidth);
    const height = Math.max(112, host.clientHeight || 420);
    const chart = createChart(host, {
      width,
      height,
      layout: {
        background: { type: ColorType.Solid, color: pal.chartBg },
        textColor: pal.axisText,
      },
      grid: {
        vertLines: { color: pal.grid },
        horzLines: { color: pal.grid },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: pal.crosshair, labelBackgroundColor: pal.subtleBg },
        horzLine: { color: pal.crosshair, labelBackgroundColor: pal.subtleBg },
      },
      localization: { locale: "zh-CN", dateFormat: "yyyy-MM-dd" },
      rightPriceScale: { entireTextOnly: true, borderColor: pal.frameStroke },
      timeScale: { borderColor: pal.frameStroke },
    });
    const stopType = followChartType(chart, host);
    chartRef.current = chart;

    const candle = chart.addCandlestickSeries({
      upColor: pal.up,
      downColor: pal.down,
      borderUpColor: pal.up,
      borderDownColor: pal.down,
      wickUpColor: pal.up,
      wickDownColor: pal.down,
    });
    candle.priceScale().applyOptions({ scaleMargins: { top: 0.07, bottom: 0.31 } });
    candle.setData(cleanBars.map((b) => ({ time: b.iso as Time, open: b.o, high: b.h, low: b.l, close: b.c })));
    candleRef.current = candle;

    if (showMA) {
      const ma5 = chart.addLineSeries({ color: pal.optic, lineWidth: 1, lastValueVisible: false, priceLineVisible: false });
      const ma10 = chart.addLineSeries({ color: pal.gold, lineWidth: 1, lastValueVisible: false, priceLineVisible: false });
      const ma20 = chart.addLineSeries({ color: pal.purple, lineWidth: 1, lastValueVisible: false, priceLineVisible: false });
      const ma60 = chart.addLineSeries({ color: pal.axisText, lineWidth: 1, lineStyle: LineStyle.Dotted, lastValueVisible: false, priceLineVisible: false });
      ma5.setData(cleanBars.map((b) => pricePoint(b.iso as Time,b.ma5)));
      ma10.setData(cleanBars.map((b) => pricePoint(b.iso as Time,b.ma10)));
      ma20.setData(cleanBars.map((b) => pricePoint(b.iso as Time,b.ma20)));
      ma60.setData(cleanBars.map((b) => pricePoint(b.iso as Time,b.ma60)));
      maRefs.current = { ma5, ma10, ma20, ma60 };
    } else {
      maRefs.current = null;
    }

    if (showBoll) {
      const bU = chart.addLineSeries({ color: pal.purpleRgba(0.7), lineWidth: 1, lineStyle: LineStyle.Dashed, lastValueVisible: false, priceLineVisible: false });
      const bL = chart.addLineSeries({ color: pal.purpleRgba(0.7), lineWidth: 1, lineStyle: LineStyle.Dashed, lastValueVisible: false, priceLineVisible: false });
      bU.setData(cleanBars.map((b) => pricePoint(b.iso as Time,b.bollU)));
      bL.setData(cleanBars.map((b) => pricePoint(b.iso as Time,b.bollL)));
      bollRefs.current = { bU, bL };
    } else {
      bollRefs.current = null;
    }

    if (subIndicator === "vol") {
      const volSeries = chart.addHistogramSeries({
        priceFormat: { type: "volume" },
        priceScaleId: "sub",
        lastValueVisible: false, priceLineVisible: false,
      });
      chart.priceScale("sub").applyOptions({ scaleMargins: { top: 0.80, bottom: 0.01 } });
      volSeries.setData(cleanBars.map(bar => amountPoint(bar, pal)));
      volRef.current = volSeries;
      macdHistRef.current = null;
      difRef.current = null;
      deaRef.current = null;
    } else {
      const hist = chart.addHistogramSeries({ priceScaleId: "sub", lastValueVisible: false, priceLineVisible: false });
      const dif = chart.addLineSeries({ priceScaleId: "sub", color: pal.optic, lineWidth: 1, lastValueVisible: false, priceLineVisible: false });
      const dea = chart.addLineSeries({ priceScaleId: "sub", color: pal.gold, lineWidth: 1, lastValueVisible: false, priceLineVisible: false });
      chart.priceScale("sub").applyOptions({ scaleMargins: { top: 0.8, bottom: 0.02 } });
      hist.setData(
        cleanBars.map((b) => ({
          time: b.iso as Time,
          value: b.macd,
          color: b.macd >= 0 ? pal.upRgba(0.75) : pal.downRgba(0.75),
        }))
      );
      dif.setData(cleanBars.map((b) => ({ time: b.iso as Time, value: b.dif })));
      dea.setData(cleanBars.map((b) => ({ time: b.iso as Time, value: b.dea })));
      volRef.current = null;
      macdHistRef.current = hist;
      difRef.current = dif;
      deaRef.current = dea;
    }

    appliedBarsRef.current = cleanBars;

    const resetRange = () => chart.timeScale().setVisibleLogicalRange(
      initialBarWindow(appliedBarsRef.current.length, host.clientWidth)
    );
    const applyRange = () => {
      const saved = places.chart(position,appliedBarsRef.current);
      if (saved) chart.timeScale().setVisibleLogicalRange(saved);
      else resetRange();
    };
    applyRange();
    const release=mainChart&&period==="day"&&symbolKey&&useTerminalStore.getState().chartLayoutMode==="single"?registerViewport(symbolKey,chart):null;
    const onDouble=()=>{if(!range.current)resetRange();};
    host.addEventListener("dblclick", onDouble);
    chart.subscribeCrosshairMove(({ time, logical }) => {
      if (onHoverRef.current) {
        onHoverRef.current(time && logical !== undefined ? appliedBarsRef.current[logical] ?? null : null);
      }
    });

    chart.subscribeClick((param) => {
      if(range.current)return;
      const mode = pickModeRef.current;
      if (mode && param.point) {
        if (param.point.y > (host.clientHeight - 26) * 0.73) return;
        const px = candle.coordinateToPrice(param.point.y);
        if (px !== null && Number.isFinite(px) && px > 0) {
          onPickRef.current(mode, Number(px.toFixed(2)));
        }
        return;
      }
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
    const onScale = (e: PointerEvent) => { if (e.buttons && refreshLayer.current) scheduleOverlay(); };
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
      if (!needsRange) places.saveChart(position,appliedBarsRef.current,chart.timeScale().getVisibleLogicalRange());
      chart.timeScale().unsubscribeVisibleLogicalRangeChange(scheduleOverlay);
      release?.();host.removeEventListener("dblclick", onDouble);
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
      chart.remove();
      chartRef.current = null;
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
    const isIncremental = sameFirst && cleanBars.length >= prev.length && cleanBars.length - prev.length <= 2
      && prev[prev.length-1]?.iso===cleanBars[prev.length-1]?.iso
      && prev.slice(0,-1).every((bar,i) => bar.iso===cleanBars[i].iso && bar.c===cleanBars[i].c &&
        bar.o===cleanBars[i].o && bar.l===cleanBars[i].l && bar.h===cleanBars[i].h &&
        observedAmount(bar)===observedAmount(cleanBars[i]) && bar.vMult===cleanBars[i].vMult &&
        bar.ma5===cleanBars[i].ma5 && bar.ma10===cleanBars[i].ma10 && bar.ma20===cleanBars[i].ma20 &&
        bar.ma60===cleanBars[i].ma60 && bar.bollU===cleanBars[i].bollU && bar.bollL===cleanBars[i].bollL &&
        bar.macd===cleanBars[i].macd && bar.dif===cleanBars[i].dif && bar.dea===cleanBars[i].dea);

    if (isIncremental) {
      const startIdx = Math.max(0, prev.length - 1);
      for (let i = startIdx; i < cleanBars.length; i++) {
        const b = cleanBars[i];
        const t = b.iso as Time;
        candle.update({ time: t, open: b.o, high: b.h, low: b.l, close: b.c });
        maRefs.current?.ma5.update(pricePoint(t,b.ma5));
        maRefs.current?.ma10.update(pricePoint(t,b.ma10));
        maRefs.current?.ma20.update(pricePoint(t,b.ma20));
        maRefs.current?.ma60.update(pricePoint(t,b.ma60));
        bollRefs.current?.bU.update(pricePoint(t,b.bollU));
        bollRefs.current?.bL.update(pricePoint(t,b.bollL));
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

    places.saveChart(position,prev,chart.timeScale().getVisibleLogicalRange());
    candle.setData(cleanBars.map((b) => ({ time: b.iso as Time, open: b.o, high: b.h, low: b.l, close: b.c })));
    maRefs.current?.ma5.setData(cleanBars.map((b) => pricePoint(b.iso as Time,b.ma5)));
    maRefs.current?.ma10.setData(cleanBars.map((b) => pricePoint(b.iso as Time,b.ma10)));
    maRefs.current?.ma20.setData(cleanBars.map((b) => pricePoint(b.iso as Time,b.ma20)));
    maRefs.current?.ma60.setData(cleanBars.map((b) => pricePoint(b.iso as Time,b.ma60)));
    bollRefs.current?.bU.setData(cleanBars.map((b) => pricePoint(b.iso as Time,b.bollU)));
    bollRefs.current?.bL.setData(cleanBars.map((b) => pricePoint(b.iso as Time,b.bollL)));
    volRef.current?.setData(cleanBars.map(bar => amountPoint(bar, pal)));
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
    chart.timeScale().setVisibleLogicalRange(places.chart(position,cleanBars) ?? initialBarWindow(cleanBars.length, hostRef.current?.clientWidth ?? 0));
  }, [cleanBars, opticTheme, colorScheme, places, position]);

  // Apply real-time WebSocket tick incrementally onto the latest candle bar
  useEffect(() => {
    const candle = candleRef.current;
    const latest = appliedBarsRef.current[appliedBarsRef.current.length - 1];
    if (!candle || !latest || !liveTick || !Number.isFinite(liveTick.price) || liveTick.price <= 0) {
      return;
    }
    if (!liveTick.synced_at || !liveTick.trade_date || latest.iso.slice(0, 10) !== liveTick.trade_date) return;
    if (symbolKey && liveTick.symbol && liveTick.symbol.toUpperCase() !== symbolKey) {
      return;
    }
    const px = liveTick.price;
    candle.update({
      time: latest.iso as Time,
      open: latest.o,
      high: Math.max(latest.h, px),
      low: Math.min(latest.l, px),
      close: px,
    });
  }, [liveTick, symbolKey, cleanBars, structureKey]);

  useEffect(() => {
    const candle = candleRef.current;
    if (!candle) return;
    for (const pl of priceLinesRef.current) candle.removePriceLine(pl);
    priceLinesRef.current = [];

    const pal = getThemeColors(opticTheme, colorScheme);

    const levels = [
      [trigPrice, pal.gold, showRiskSandbox ? "进场" : "低吸", LineStyle.Dashed],
      [stopPrice, pal.down, "止损", LineStyle.Dotted],
      [showRiskSandbox ? targetPrice : 0, pal.up, "目标", LineStyle.Dashed],
    ] as const;
    for (const [price, color, title, lineStyle] of levels) {
      if (price > 0 && Number.isFinite(price)) {
        priceLinesRef.current.push(candle.createPriceLine({
          price, color, title, lineStyle, lineWidth: 1, axisLabelVisible: true,
        }));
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
  }, [structureKey, effectivePeriod, cleanBars, trigPrice, stopPrice, targetPrice, showRiskSandbox, showChip, chipBins, showMarkers, markers, opticTheme, colorScheme]);

  return (
    <div
      ref={hostRef}
      className={`relative h-full w-full overflow-hidden ${
        pickMode ? "cursor-crosshair ring-1 ring-inset ring-gold" : ""
      }`}
    >
      {readout}
      <canvas ref={overlayRef} className="pointer-events-none absolute inset-0 z-10 h-full w-full" />
      {selection&&<RangeOverlay host={hostRef} chart={chartRef} bars={cleanBars} selection={selection} paint={paintRange}/>}
      {journalLayer && <TradingLayer key={symbolKey} symbol={symbolKey} host={hostRef} candle={candleRef} chart={chartRef}
        refresh={refreshLayer} bars={cleanBars} tick={liveTick} />}
      {pickMode && (
        <div className="pointer-events-none absolute left-3 top-2 z-20 rounded bg-gold px-2 py-0.5 text-[11px] font-semibold text-slate-950">
          点选{pickMode === "trig" ? "低吸" : "止损"}价位，核对后可开启提醒。Esc 取消
        </div>
      )}
    </div>
  );
}

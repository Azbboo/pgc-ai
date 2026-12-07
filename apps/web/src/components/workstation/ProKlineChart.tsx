"use client";

import { useEffect, useMemo, useRef } from "react";
import {
  ColorType,
  CrosshairMode,
  createChart,
  LineStyle,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import { sanitizeAshareBars } from "@/lib/klineHelpers";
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
  onSelectMarker?: (marker: KlineMarkerItem) => void;
  pickMode: "trig" | "stop" | null;
  opticTheme: OpticTheme;
  liveTick?: LiveTick;
  compact?: boolean;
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
  markers = [],
  showMarkers = false,
  onSelectMarker,
  pickMode,
  opticTheme,
  liveTick,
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
  const rangeKeyRef = useRef<string>("");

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
  const firstIso = cleanBars[0]?.iso ?? "";
  const structureKey = `${symbolKey}|${effectivePeriod}|${showMA}|${showBoll}|${subIndicator}|${opticTheme}|${colorScheme}|${cleanBars.length > 0 ? "1" : "0"}`;

  const drawChipOverlay = () => {
    const canvas = overlayRef.current;
    const candle = candleRef.current;
    const host = hostRef.current;
    if (!canvas || !candle || !host) return;

    const dpr = window.devicePixelRatio || 1;
    const w = host.clientWidth;
    const h = host.clientHeight;
    if (w <= 0 || h <= 0) return;

    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    const pal = getThemeColors(opticTheme, colorScheme);
    const plotW = Math.max(60, w - 66);

    if (showRiskSandbox && trigPrice > 0 && stopPrice > 0 && targetPrice > 0) {
      const yEntry = candle.priceToCoordinate(trigPrice);
      const yStop = candle.priceToCoordinate(stopPrice);
      const yTarget = candle.priceToCoordinate(targetPrice);
      const bandLeft = Math.max(12, Math.round(plotW * 0.56));
      const bandW = Math.max(80, plotW - bandLeft - 4);
      const maxY = h * 0.75;

      if (yEntry !== null && yTarget !== null) {
        const topY = Math.max(8, Math.min(yEntry, yTarget));
        const botY = Math.min(maxY, Math.max(yEntry, yTarget));
        if (botY > topY + 2) {
          ctx.fillStyle = pal.upRgba(0.14);
          ctx.fillRect(bandLeft, topY, bandW, botY - topY);
          ctx.strokeStyle = pal.upRgba(0.55);
          ctx.lineWidth = 1;
          ctx.strokeRect(bandLeft, topY, bandW, botY - topY);
          const upPct = ((targetPrice - trigPrice) / Math.max(trigPrice, 0.01)) * 100;
          ctx.fillStyle = pal.up;
          ctx.font = "600 10.5px 'JetBrains Mono', monospace";
          ctx.textAlign = "right";
          ctx.fillText(`盈利区 +${upPct.toFixed(1)}%`, bandLeft + bandW - 6, Math.max(topY + 13, 18));
        }
      }

      if (yEntry !== null && yStop !== null) {
        const topY = Math.max(8, Math.min(yEntry, yStop));
        const botY = Math.min(maxY, Math.max(yEntry, yStop));
        if (botY > topY + 2) {
          ctx.fillStyle = pal.downRgba(0.16);
          ctx.fillRect(bandLeft, topY, bandW, botY - topY);
          ctx.strokeStyle = pal.downRgba(0.55);
          ctx.lineWidth = 1;
          ctx.strokeRect(bandLeft, topY, bandW, botY - topY);
          const dnPct = ((stopPrice - trigPrice) / Math.max(trigPrice, 0.01)) * 100;
          ctx.fillStyle = pal.down;
          ctx.font = "600 10.5px 'JetBrains Mono', monospace";
          ctx.textAlign = "right";
          ctx.fillText(`止损区 ${dnPct.toFixed(1)}%`, bandLeft + bandW - 6, Math.min(botY - 5, maxY - 4));
        }
      }

      if (yEntry !== null && yEntry >= 12 && yEntry <= maxY) {
        const risk = Math.max(trigPrice - stopPrice, 0.0001);
        const reward = Math.max(targetPrice - trigPrice, 0);
        const rr = reward / risk;
        const rrBadge = `盈亏比 ${rr.toFixed(2)}:1`;
        ctx.font = "700 10.5px 'JetBrains Mono', monospace";
        const tw = ctx.measureText(rrBadge).width + 12;
        ctx.fillStyle = rr >= 2.2 ? pal.goldRgba(0.92) : pal.opticRgba(0.9);
        ctx.beginPath();
        ctx.roundRect(bandLeft + 6, yEntry - 9, tw, 18, 4);
        ctx.fill();
        ctx.fillStyle = "#0b0f17";
        ctx.textAlign = "left";
        ctx.fillText(rrBadge, bandLeft + 12, yEntry + 3.5);
      }
      ctx.textAlign = "left";
    }

    if (!showChip || chipBins.length === 0) return;

    const maxBarW = Math.min(130, plotW * 0.24);
    const peak = Math.max(...chipBins.map((b) => b.weight), 0.01);

    for (const bin of chipBins) {
      const y = candle.priceToCoordinate(bin.price);
      if (y === null || y < 12 || y > h * 0.72) continue;
      const bw = Math.max(4, (bin.weight / peak) * maxBarW);
      const isPeak = bin.weight >= peak * 0.82;
      ctx.fillStyle = isPeak ? pal.goldRgba(0.48) : pal.opticRgba(0.24);
      ctx.fillRect(plotW - bw, y - 4, bw, 8);
    }
    ctx.fillStyle = pal.gold;
    ctx.font = "600 10px 'JetBrains Mono', monospace";
    ctx.fillText("筹码分布峰", plotW - 64, 18);
  };

  // Build chart structure ONLY when symbol/period/indicators/theme/empty-state changes
  useEffect(() => {
    const host = hostRef.current;
    if (!host || cleanBars.length === 0) return;

    const pal = getThemeColors(opticTheme, colorScheme);
    const width = Math.max(240, host.clientWidth);
    const height = Math.max(220, host.clientHeight || 420);
    const chart = createChart(host, {
      width,
      height,
      layout: {
        background: { type: ColorType.Solid, color: pal.chartBg },
        textColor: pal.axisText,
        fontFamily: "'JetBrains Mono', monospace",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: pal.grid },
        horzLines: { color: pal.grid },
      },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: pal.frameStroke },
      timeScale: { borderColor: pal.frameStroke },
    });
    chartRef.current = chart;

    const candle = chart.addCandlestickSeries({
      upColor: pal.up,
      downColor: pal.down,
      borderUpColor: pal.up,
      borderDownColor: pal.down,
      wickUpColor: pal.up,
      wickDownColor: pal.down,
    });
    candle.priceScale().applyOptions({ scaleMargins: { top: 0.06, bottom: 0.27 } });
    candle.setData(
      cleanBars.map((b) => ({
        time: b.iso as Time,
        open: b.o,
        high: b.h,
        low: b.l,
        close: b.c,
      }))
    );
    candleRef.current = candle;

    if (showMA) {
      const ma5 = chart.addLineSeries({ color: pal.optic, lineWidth: 1, priceLineVisible: false });
      const ma10 = chart.addLineSeries({ color: pal.gold, lineWidth: 1, priceLineVisible: false });
      const ma20 = chart.addLineSeries({ color: pal.purple, lineWidth: 1, priceLineVisible: false });
      const ma60 = chart.addLineSeries({ color: pal.axisText, lineWidth: 1, lineStyle: LineStyle.Dotted, priceLineVisible: false });
      ma5.setData(cleanBars.map((b) => ({ time: b.iso as Time, value: b.ma5 })));
      ma10.setData(cleanBars.map((b) => ({ time: b.iso as Time, value: b.ma10 })));
      ma20.setData(cleanBars.map((b) => ({ time: b.iso as Time, value: b.ma20 })));
      ma60.setData(cleanBars.map((b) => ({ time: b.iso as Time, value: b.ma60 })));
      maRefs.current = { ma5, ma10, ma20, ma60 };
    } else {
      maRefs.current = null;
    }

    if (showBoll) {
      const bU = chart.addLineSeries({ color: pal.purpleRgba(0.7), lineWidth: 1, lineStyle: LineStyle.Dashed, priceLineVisible: false });
      const bL = chart.addLineSeries({ color: pal.purpleRgba(0.7), lineWidth: 1, lineStyle: LineStyle.Dashed, priceLineVisible: false });
      bU.setData(cleanBars.map((b) => ({ time: b.iso as Time, value: b.bollU })));
      bL.setData(cleanBars.map((b) => ({ time: b.iso as Time, value: b.bollL })));
      bollRefs.current = { bU, bL };
    } else {
      bollRefs.current = null;
    }

    if (subIndicator === "vol") {
      const volSeries = chart.addHistogramSeries({
        priceFormat: { type: "volume" },
        priceScaleId: "sub",
        priceLineVisible: false,
      });
      chart.priceScale("sub").applyOptions({ scaleMargins: { top: 0.77, bottom: 0 } });
      volSeries.setData(
        cleanBars.map((b) => ({
          time: b.iso as Time,
          value: b.turnoverYi,
          color:
            b.vMult >= 1.5 && b.vMult <= 3.0
              ? pal.goldRgba(0.85)
              : b.c >= b.o
              ? pal.upRgba(0.52)
              : pal.downRgba(0.52),
        }))
      );
      volRef.current = volSeries;
      macdHistRef.current = null;
      difRef.current = null;
      deaRef.current = null;
    } else {
      const hist = chart.addHistogramSeries({ priceScaleId: "sub", priceLineVisible: false });
      const dif = chart.addLineSeries({ priceScaleId: "sub", color: pal.optic, lineWidth: 1, priceLineVisible: false });
      const dea = chart.addLineSeries({ priceScaleId: "sub", color: pal.gold, lineWidth: 1, priceLineVisible: false });
      chart.priceScale("sub").applyOptions({ scaleMargins: { top: 0.76, bottom: 0.02 } });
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
    rangeKeyRef.current = `${firstIso}|${cleanBars.length}`;

    if (cleanBars.length <= 130) {
      chart.timeScale().fitContent();
    } else {
      chart.timeScale().setVisibleLogicalRange({
        from: Math.max(0, cleanBars.length - 115),
        to: cleanBars.length + 3,
      });
    }

    chart.subscribeClick((param) => {
      const mode = pickModeRef.current;
      if (mode && param.point) {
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

    chart.timeScale().subscribeVisibleLogicalRangeChange(() => {
      window.requestAnimationFrame(drawChipOverlay);
    });

    const ro = new ResizeObserver(() => {
      if (host.clientWidth > 0 && host.clientHeight > 0) {
        chart.applyOptions({ width: host.clientWidth, height: host.clientHeight });
        window.requestAnimationFrame(drawChipOverlay);
      }
    });
    ro.observe(host);
    const raf = window.requestAnimationFrame(drawChipOverlay);

    return () => {
      window.cancelAnimationFrame(raf);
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
      chart.remove();
      chartRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [structureKey]);

  // Incrementally update tail bar(s) or reset data when range changes, preserving zoom/pan
  useEffect(() => {
    const candle = candleRef.current;
    const chart = chartRef.current;
    if (!candle || !chart || cleanBars.length === 0) return;

    const prev = appliedBarsRef.current;
    if (prev === cleanBars) return;

    const pal = getThemeColors(opticTheme, colorScheme);
    const sameFirst = prev.length > 0 && prev[0].iso === cleanBars[0].iso;
    const isIncremental = sameFirst && cleanBars.length >= prev.length && cleanBars.length - prev.length <= 2;

    if (isIncremental) {
      const startIdx = Math.max(0, prev.length - 1);
      for (let i = startIdx; i < cleanBars.length; i++) {
        const b = cleanBars[i];
        const t = b.iso as Time;
        candle.update({ time: t, open: b.o, high: b.h, low: b.l, close: b.c });
        maRefs.current?.ma5.update({ time: t, value: b.ma5 });
        maRefs.current?.ma10.update({ time: t, value: b.ma10 });
        maRefs.current?.ma20.update({ time: t, value: b.ma20 });
        maRefs.current?.ma60.update({ time: t, value: b.ma60 });
        bollRefs.current?.bU.update({ time: t, value: b.bollU });
        bollRefs.current?.bL.update({ time: t, value: b.bollL });
        volRef.current?.update({
          time: t,
          value: b.turnoverYi,
          color:
            b.vMult >= 1.5 && b.vMult <= 3.0
              ? pal.goldRgba(0.85)
              : b.c >= b.o
              ? pal.upRgba(0.52)
              : pal.downRgba(0.52),
        });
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

    // Range changed (e.g. 1y -> 3y): refresh full series data cleanly
    candle.setData(cleanBars.map((b) => ({ time: b.iso as Time, open: b.o, high: b.h, low: b.l, close: b.c })));
    maRefs.current?.ma5.setData(cleanBars.map((b) => ({ time: b.iso as Time, value: b.ma5 })));
    maRefs.current?.ma10.setData(cleanBars.map((b) => ({ time: b.iso as Time, value: b.ma10 })));
    maRefs.current?.ma20.setData(cleanBars.map((b) => ({ time: b.iso as Time, value: b.ma20 })));
    maRefs.current?.ma60.setData(cleanBars.map((b) => ({ time: b.iso as Time, value: b.ma60 })));
    bollRefs.current?.bU.setData(cleanBars.map((b) => ({ time: b.iso as Time, value: b.bollU })));
    bollRefs.current?.bL.setData(cleanBars.map((b) => ({ time: b.iso as Time, value: b.bollL })));
    volRef.current?.setData(
      cleanBars.map((b) => ({
        time: b.iso as Time,
        value: b.turnoverYi,
        color:
          b.vMult >= 1.5 && b.vMult <= 3.0
            ? pal.goldRgba(0.85)
            : b.c >= b.o
            ? pal.upRgba(0.52)
            : pal.downRgba(0.52),
      }))
    );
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
    if (cleanBars.length <= 130) {
      chart.timeScale().fitContent();
    } else {
      chart.timeScale().setVisibleLogicalRange({
        from: Math.max(0, cleanBars.length - 115),
        to: cleanBars.length + 3,
      });
    }
  }, [cleanBars, opticTheme, colorScheme]);

  // Apply real-time WebSocket tick incrementally onto the latest candle bar
  useEffect(() => {
    const candle = candleRef.current;
    const latest = appliedBarsRef.current[appliedBarsRef.current.length - 1];
    if (!candle || !latest || !liveTick || !Number.isFinite(liveTick.price) || liveTick.price <= 0) {
      return;
    }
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
  }, [liveTick, symbolKey]);

  useEffect(() => {
    const candle = candleRef.current;
    if (!candle) return;
    for (const pl of priceLinesRef.current) candle.removePriceLine(pl);
    priceLinesRef.current = [];

    const pal = getThemeColors(opticTheme, colorScheme);

    if (trigPrice > 0) {
      priceLinesRef.current.push(
        candle.createPriceLine({
          price: trigPrice,
          color: pal.gold,
          lineWidth: 1,
          lineStyle: LineStyle.Dashed,
          axisLabelVisible: true,
          title: showRiskSandbox ? `进场 ${trigPrice.toFixed(2)}` : `低吸提醒 ${trigPrice.toFixed(2)}`,
        })
      );
    }
    if (stopPrice > 0) {
      priceLinesRef.current.push(
        candle.createPriceLine({
          price: stopPrice,
          color: pal.down,
          lineWidth: 1,
          lineStyle: LineStyle.Dotted,
          axisLabelVisible: true,
          title: showRiskSandbox ? `止损 ${stopPrice.toFixed(2)}` : `止损提醒 ${stopPrice.toFixed(2)}`,
        })
      );
    }
    if (showRiskSandbox && targetPrice > 0) {
      priceLinesRef.current.push(
        candle.createPriceLine({
          price: targetPrice,
          color: pal.up,
          lineWidth: 1,
          lineStyle: LineStyle.Dashed,
          axisLabelVisible: true,
          title: `止盈目标 ${targetPrice.toFixed(2)}`,
        })
      );
    }

    if (effectivePeriod === "day" && showMarkers && markers.length > 0) {
      const barDateSet = new Set(cleanBars.map((b) => b.iso));
      const tvMarkers: SeriesMarker<Time>[] = markers
        .filter((m) => barDateSet.has(m.date))
        .map((m) => {
          if (m.kind === "lhb_buy") {
            return { time: m.date as Time, position: "belowBar", shape: "arrowUp", color: pal.gold, text: m.short_label };
          }
          if (m.kind === "lhb_sell") {
            return { time: m.date as Time, position: "aboveBar", shape: "arrowDown", color: pal.purple, text: m.short_label };
          }
          if (m.kind === "zb") {
            return { time: m.date as Time, position: "aboveBar", shape: "square", color: pal.down, text: "炸" };
          }
          return { time: m.date as Time, position: "aboveBar", shape: "circle", color: pal.up, text: m.short_label };
        });
      candle.setMarkers(tvMarkers);
    } else {
      candle.setMarkers([]);
    }

    const raf = window.requestAnimationFrame(drawChipOverlay);
    return () => window.cancelAnimationFrame(raf);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [effectivePeriod, cleanBars, trigPrice, stopPrice, targetPrice, showRiskSandbox, showChip, chipBins, showMarkers, markers, opticTheme, colorScheme]);

  return (
    <div
      ref={hostRef}
      className={`relative h-full w-full overflow-hidden ${
        pickMode ? "cursor-crosshair ring-1 ring-inset ring-gold" : ""
      }`}
    >
      <canvas ref={overlayRef} className="pointer-events-none absolute inset-0 z-10 h-full w-full" />
      {pickMode && (
        <div className="pointer-events-none absolute left-3 top-2 z-20 rounded bg-gold px-2 py-0.5 text-[11px] font-semibold text-slate-950">
          点击 K 线任意价位设置「{pickMode === "trig" ? "到价低吸提醒" : "破位止损提醒"}」（按 ESC 取消）
        </div>
      )}
    </div>
  );
}

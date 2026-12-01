"use client";

import { useEffect, useRef } from "react";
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
  period: KlinePeriod;
  bars: UniversalKlineBar[];
  intradayBars: IntradayBarPoint[];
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

/** Pro Financial Chart supporting Intraday (分时+均价线+十字光标) AND Multi-Period Day/Week/Month K-Line + MA/BOLL/Volume/MACD/Chip/DNA Markers/Risk Sandbox. */
export function ProKlineChart({
  period,
  bars,
  intradayBars,
  prevClose,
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
  compact = false,
  onPickPrice,
}: Props) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const overlayRef = useRef<HTMLCanvasElement | null>(null);
  const intradayCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const intradayHoverIdxRef = useRef<number | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const priceLinesRef = useRef<IPriceLine[]>([]);
  const pickModeRef = useRef(pickMode);
  const onPickRef = useRef(onPickPrice);
  const markersRef = useRef(markers);
  const onSelectMarkerRef = useRef(onSelectMarker);

  pickModeRef.current = pickMode;
  onPickRef.current = onPickPrice;
  markersRef.current = markers;
  onSelectMarkerRef.current = onSelectMarker;

  // --- Mode 1: Full-Size High-DPI Intraday 分时 + 均价黄线 + 悬停十字光标 Canvas ---
  useEffect(() => {
    if (period !== "intraday") return;
    const canvas = intradayCanvasRef.current;
    const host = hostRef.current;
    if (!canvas || !host || intradayBars.length === 0) return;

    const effective =
      liveTick && intradayBars.length > 0
        ? [
            ...intradayBars.slice(0, -1),
            {
              ...intradayBars[intradayBars.length - 1],
              price: liveTick.price,
              vwap: liveTick.vwap,
              pct: liveTick.pct_chg,
            },
          ]
        : intradayBars;

    const padL = compact ? 44 : 56;
    const padR = compact ? 46 : 56;
    const padT = compact ? 16 : 20;

    const paint = () => {
      const dpr = window.devicePixelRatio || 1;
      const w = host.clientWidth;
      const h = host.clientHeight;
      if (w <= 0 || h <= 0) return;
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      const isLight = opticTheme === "daylight";
      ctx.fillStyle = isLight ? "#ffffff" : "#0b0f17";
      ctx.fillRect(0, 0, w, h);

      const priceH = Math.round(h * (compact ? 0.68 : 0.72));
      const volTop = padT + priceH + (compact ? 10 : 14);
      const volH = Math.max(24, h - volTop - 22);
      const plotW = Math.max(60, w - padL - padR);

      const base = prevClose > 0 ? prevClose : effective[0].price;
      const maxDev = Math.max(
        0.02,
        ...effective.map((b) => Math.abs(b.price - base) / Math.max(base, 0.01)),
        ...effective.map((b) => Math.abs(b.vwap - base) / Math.max(base, 0.01))
      );
      const span = maxDev * 1.15;

      const yOf = (px: number) => {
        const dev = (px - base) / Math.max(base, 0.01);
        return padT + ((span - dev) / (2 * span)) * priceH;
      };
      const xOf = (i: number) => padL + (i / Math.max(1, effective.length - 1)) * plotW;

      // Horizontal grid lines (5 levels)
      ctx.font = compact
        ? "500 9.5px 'JetBrains Mono', monospace"
        : "500 11px 'JetBrains Mono', monospace";
      for (let step = 0; step <= 4; step++) {
        const frac = step / 4;
        const y = padT + frac * priceH;
        const pctVal = (span - frac * 2 * span) * 100;
        const pxVal = base * (1 + pctVal / 100);

        ctx.strokeStyle =
          step === 2
            ? isLight
              ? "rgba(15,23,42,0.22)"
              : "rgba(148,163,184,0.28)"
            : isLight
            ? "rgba(15,23,42,0.05)"
            : "rgba(148,163,184,0.06)";
        ctx.setLineDash(step === 2 ? [4, 4] : []);
        ctx.beginPath();
        ctx.moveTo(padL, y);
        ctx.lineTo(w - padR, y);
        ctx.stroke();
        ctx.setLineDash([]);

        const col =
          pctVal > 0.01
            ? isLight
              ? "#e11d48"
              : "#f23645"
            : pctVal < -0.01
            ? isLight
              ? "#059669"
              : "#089981"
            : isLight
            ? "#475569"
            : "#94a3b8";

        ctx.fillStyle = col;
        ctx.textAlign = "right";
        ctx.fillText(pxVal.toFixed(2), padL - 5, y + 3.5);
        ctx.textAlign = "left";
        ctx.fillText(`${pctVal > 0 ? "+" : ""}${pctVal.toFixed(1)}%`, w - padR + 5, y + 3.5);
      }

      // Price area subtle gradient
      const grad = ctx.createLinearGradient(0, padT, 0, padT + priceH);
      grad.addColorStop(0, "rgba(56, 189, 248, 0.16)");
      grad.addColorStop(1, "rgba(56, 189, 248, 0.0)");
      ctx.fillStyle = grad;
      ctx.beginPath();
      effective.forEach((b, i) => {
        const x = xOf(i);
        const y = yOf(b.price);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.lineTo(xOf(effective.length - 1), padT + priceH);
      ctx.lineTo(xOf(0), padT + priceH);
      ctx.closePath();
      ctx.fill();

      // Volume bars
      const maxVol = Math.max(1, ...effective.map((b) => b.volRatio));
      const bw = Math.max(2, plotW / Math.max(1, effective.length) - 2.5);
      effective.forEach((b, i) => {
        const prevP = i > 0 ? effective[i - 1].price : base;
        const bh = (b.volRatio / maxVol) * volH;
        const isHovered = intradayHoverIdxRef.current === i;
        ctx.fillStyle =
          b.price >= prevP
            ? isHovered
              ? "rgba(242,54,69,0.95)"
              : "rgba(242,54,69,0.62)"
            : isHovered
            ? "rgba(8,153,129,0.95)"
            : "rgba(8,153,129,0.62)";
        ctx.fillRect(xOf(i) - bw / 2, volTop + (volH - bh), bw, bh);
      });

      // Average line (均价黄线)
      ctx.strokeStyle = "#f59e0b";
      ctx.lineWidth = compact ? 1.3 : 1.6;
      ctx.beginPath();
      effective.forEach((b, i) => {
        if (i === 0) ctx.moveTo(xOf(i), yOf(b.vwap));
        else ctx.lineTo(xOf(i), yOf(b.vwap));
      });
      ctx.stroke();

      // Price blue line (分时价线)
      ctx.strokeStyle = "#38bdf8";
      ctx.lineWidth = compact ? 1.6 : 2;
      ctx.beginPath();
      effective.forEach((b, i) => {
        if (i === 0) ctx.moveTo(xOf(i), yOf(b.price));
        else ctx.lineTo(xOf(i), yOf(b.price));
      });
      ctx.stroke();

      // Time axis landmarks
      ctx.fillStyle = isLight ? "#475569" : "#94a3b8";
      ctx.textAlign = "center";
      const timePts = compact
        ? [0, Math.floor(effective.length * 0.5), effective.length - 1]
        : [
            0,
            Math.floor(effective.length * 0.25),
            Math.floor(effective.length * 0.5),
            Math.floor(effective.length * 0.75),
            effective.length - 1,
          ];
      timePts.forEach((idx) => {
        if (effective[idx]) ctx.fillText(effective[idx].time, xOf(idx), h - 6);
      });

      // Interactive Hover Crosshair & Live HUD Readout
      const hi = intradayHoverIdxRef.current;
      if (hi !== null && effective[hi]) {
        const pt = effective[hi];
        const cx = xOf(hi);
        const cy = yOf(pt.price);
        const vy = yOf(pt.vwap);
        const pct = ((pt.price - base) / Math.max(base, 0.01)) * 100;

        // Crosshair dashed lines
        ctx.strokeStyle = isLight ? "rgba(15,23,42,0.34)" : "rgba(226,232,240,0.38)";
        ctx.lineWidth = 1;
        ctx.setLineDash([3, 3]);
        ctx.beginPath();
        ctx.moveTo(cx, padT);
        ctx.lineTo(cx, volTop + volH);
        ctx.moveTo(padL, cy);
        ctx.lineTo(w - padR, cy);
        ctx.stroke();
        ctx.setLineDash([]);

        // Highlight price & avg dots
        ctx.fillStyle = "rgba(56,189,248,0.28)";
        ctx.beginPath();
        ctx.arc(cx, cy, 7, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = "#38bdf8";
        ctx.beginPath();
        ctx.arc(cx, cy, 3.2, 0, Math.PI * 2);
        ctx.fill();

        ctx.fillStyle = "#f59e0b";
        ctx.beginPath();
        ctx.arc(cx, vy, 2.8, 0, Math.PI * 2);
        ctx.fill();

        // Axis price pill (left) + pct pill (right)
        const pillColor = pct >= 0 ? "#f23645" : "#089981";
        ctx.fillStyle = pillColor;
        ctx.fillRect(2, cy - 8, padL - 4, 16);
        ctx.fillRect(w - padR + 2, cy - 8, padR - 4, 16);
        ctx.fillStyle = "#ffffff";
        ctx.font = "600 9.5px 'JetBrains Mono', monospace";
        ctx.textAlign = "right";
        ctx.fillText(pt.price.toFixed(2), padL - 5, cy + 3);
        ctx.textAlign = "left";
        ctx.fillText(`${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%`, w - padR + 5, cy + 3);

        // Top Floating HUD Pill
        const aboveAvg = pt.price >= pt.vwap ? "均线上" : "均线下";
        const hudText = compact
          ? `${pt.time}  ${pt.price.toFixed(2)} (${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%)  均${pt.vwap.toFixed(2)}`
          : `${pt.time}  现价 ${pt.price.toFixed(2)} (${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%)  均价 ${pt.vwap.toFixed(2)} (${aboveAvg})  量比 ${pt.volRatio.toFixed(2)}x`;
        ctx.font = compact
          ? "600 10px 'JetBrains Mono', monospace"
          : "600 11px 'JetBrains Mono', monospace";
        const tw = ctx.measureText(hudText).width + 16;
        const bx = Math.min(Math.max(padL + 6, cx - tw / 2), w - padR - tw - 6);
        ctx.fillStyle = isLight ? "rgba(255,255,255,0.94)" : "rgba(13,18,28,0.93)";
        ctx.strokeStyle = isLight ? "rgba(15,23,42,0.16)" : "rgba(56,189,248,0.4)";
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.roundRect(bx, 3, tw, 18, 5);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = isLight ? "#0f172a" : "#f1f5f9";
        ctx.textAlign = "left";
        ctx.fillText(hudText, bx + 8, 15);
      } else {
        // Static Legend badge
        ctx.textAlign = "left";
        ctx.fillStyle = "#38bdf8";
        ctx.fillText("— 分时价", padL + 8, padT + 12);
        ctx.fillStyle = "#f59e0b";
        ctx.fillText("— 均价线", padL + (compact ? 64 : 74), padT + 12);
      }
    };

    const onMove = (e: MouseEvent) => {
      const rect = canvas.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const plotW = Math.max(60, rect.width - padL - padR);
      if (x < padL || x > rect.width - padR) {
        intradayHoverIdxRef.current = null;
      } else {
        const ratio = (x - padL) / plotW;
        intradayHoverIdxRef.current = Math.max(
          0,
          Math.min(effective.length - 1, Math.round(ratio * (effective.length - 1)))
        );
      }
      paint();
    };

    const onLeave = () => {
      intradayHoverIdxRef.current = null;
      paint();
    };

    paint();
    const ro = new ResizeObserver(paint);
    ro.observe(host);
    canvas.addEventListener("mousemove", onMove);
    canvas.addEventListener("mouseleave", onLeave);
    return () => {
      ro.disconnect();
      canvas.removeEventListener("mousemove", onMove);
      canvas.removeEventListener("mouseleave", onLeave);
    };
  }, [period, intradayBars, prevClose, opticTheme, liveTick, compact]);

  // --- Mode 2: TradingView Day / Week / Month K-Line + MA + BOLL + Volume/MACD + Chip Distribution ---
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

    const plotW = Math.max(60, w - 66);

    // 1. Long Risk-Reward Sandbox Band (红盈绿亏风险收益带)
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
          ctx.fillStyle = "rgba(242, 54, 69, 0.14)";
          ctx.fillRect(bandLeft, topY, bandW, botY - topY);
          ctx.strokeStyle = "rgba(242, 54, 69, 0.55)";
          ctx.lineWidth = 1;
          ctx.strokeRect(bandLeft, topY, bandW, botY - topY);
          const upPct = ((targetPrice - trigPrice) / Math.max(trigPrice, 0.01)) * 100;
          ctx.fillStyle = "#f23645";
          ctx.font = "600 10.5px 'JetBrains Mono', monospace";
          ctx.textAlign = "right";
          ctx.fillText(`盈利区 +${upPct.toFixed(1)}%`, bandLeft + bandW - 6, Math.max(topY + 13, 18));
        }
      }

      if (yEntry !== null && yStop !== null) {
        const topY = Math.max(8, Math.min(yEntry, yStop));
        const botY = Math.min(maxY, Math.max(yEntry, yStop));
        if (botY > topY + 2) {
          ctx.fillStyle = "rgba(8, 153, 129, 0.16)";
          ctx.fillRect(bandLeft, topY, bandW, botY - topY);
          ctx.strokeStyle = "rgba(8, 153, 129, 0.55)";
          ctx.lineWidth = 1;
          ctx.strokeRect(bandLeft, topY, bandW, botY - topY);
          const dnPct = ((stopPrice - trigPrice) / Math.max(trigPrice, 0.01)) * 100;
          ctx.fillStyle = "#089981";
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
        ctx.fillStyle = rr >= 2.2 ? "rgba(245, 158, 11, 0.92)" : "rgba(56, 189, 248, 0.9)";
        ctx.beginPath();
        ctx.roundRect(bandLeft + 6, yEntry - 9, tw, 18, 4);
        ctx.fill();
        ctx.fillStyle = "#0b0f17";
        ctx.textAlign = "left";
        ctx.fillText(rrBadge, bandLeft + 12, yEntry + 3.5);
      }
      ctx.textAlign = "left";
    }

    // 2. Chip Distribution Histogram Overlay
    if (!showChip || chipBins.length === 0) return;

    const maxBarW = Math.min(130, plotW * 0.24);
    const peak = Math.max(...chipBins.map((b) => b.weight), 0.01);

    for (const bin of chipBins) {
      const y = candle.priceToCoordinate(bin.price);
      if (y === null || y < 12 || y > h * 0.72) continue;
      const bw = Math.max(4, (bin.weight / peak) * maxBarW);
      const isPeak = bin.weight >= peak * 0.82;
      ctx.fillStyle = isPeak ? "rgba(245, 158, 11, 0.48)" : "rgba(56, 189, 248, 0.24)";
      ctx.fillRect(plotW - bw, y - 4, bw, 8);
    }
    ctx.fillStyle = "#f59e0b";
    ctx.font = "600 10px 'JetBrains Mono', monospace";
    ctx.fillText("筹码分布峰", plotW - 64, 18);
  };

  useEffect(() => {
    if (period === "intraday") return;
    const host = hostRef.current;
    if (!host || bars.length === 0) return;

    const isLight = opticTheme === "daylight";
    const chart = createChart(host, {
      width: host.clientWidth,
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
    chartRef.current = chart;

    const candle = chart.addCandlestickSeries({
      upColor: isLight ? "#e11d48" : "#f23645",
      downColor: isLight ? "#059669" : "#089981",
      borderUpColor: isLight ? "#e11d48" : "#f23645",
      borderDownColor: isLight ? "#059669" : "#089981",
      wickUpColor: isLight ? "#e11d48" : "#f23645",
      wickDownColor: isLight ? "#059669" : "#089981",
    });
    candle.priceScale().applyOptions({ scaleMargins: { top: 0.06, bottom: 0.27 } });
    candle.setData(
      bars.map((b) => ({
        time: b.iso as Time,
        open: b.o,
        high: b.h,
        low: b.l,
        close: b.c,
      }))
    );
    candleRef.current = candle;

    if (showMA) {
      const ma5 = chart.addLineSeries({ color: "#38bdf8", lineWidth: 1, priceLineVisible: false });
      const ma10 = chart.addLineSeries({ color: "#f59e0b", lineWidth: 1, priceLineVisible: false });
      const ma20 = chart.addLineSeries({ color: "#c084fc", lineWidth: 1, priceLineVisible: false });
      const ma60 = chart.addLineSeries({ color: "#94a3b8", lineWidth: 1, lineStyle: LineStyle.Dotted, priceLineVisible: false });
      ma5.setData(bars.map((b) => ({ time: b.iso as Time, value: b.ma5 })));
      ma10.setData(bars.map((b) => ({ time: b.iso as Time, value: b.ma10 })));
      ma20.setData(bars.map((b) => ({ time: b.iso as Time, value: b.ma20 })));
      ma60.setData(bars.map((b) => ({ time: b.iso as Time, value: b.ma60 })));
    }

    if (showBoll) {
      const bU = chart.addLineSeries({ color: "rgba(192,132,252,0.7)", lineWidth: 1, lineStyle: LineStyle.Dashed, priceLineVisible: false });
      const bL = chart.addLineSeries({ color: "rgba(192,132,252,0.7)", lineWidth: 1, lineStyle: LineStyle.Dashed, priceLineVisible: false });
      bU.setData(bars.map((b) => ({ time: b.iso as Time, value: b.bollU })));
      bL.setData(bars.map((b) => ({ time: b.iso as Time, value: b.bollL })));
    }

    // Bottom sub-chart: Volume (成交量/量比) OR MACD(12,26,9)
    if (subIndicator === "vol") {
      const volSeries = chart.addHistogramSeries({
        priceFormat: { type: "volume" },
        priceScaleId: "sub",
        priceLineVisible: false,
      });
      chart.priceScale("sub").applyOptions({ scaleMargins: { top: 0.77, bottom: 0 } });
      volSeries.setData(
        bars.map((b) => ({
          time: b.iso as Time,
          value: b.turnoverYi,
          color:
            b.vMult >= 1.5 && b.vMult <= 3.0
              ? "rgba(245, 158, 11, 0.85)"
              : b.c >= b.o
              ? "rgba(242, 54, 69, 0.52)"
              : "rgba(8, 153, 129, 0.52)",
        }))
      );
    } else {
      const hist = chart.addHistogramSeries({ priceScaleId: "sub", priceLineVisible: false });
      const dif = chart.addLineSeries({ priceScaleId: "sub", color: "#38bdf8", lineWidth: 1, priceLineVisible: false });
      const dea = chart.addLineSeries({ priceScaleId: "sub", color: "#f59e0b", lineWidth: 1, priceLineVisible: false });
      chart.priceScale("sub").applyOptions({ scaleMargins: { top: 0.76, bottom: 0.02 } });
      hist.setData(
        bars.map((b) => ({
          time: b.iso as Time,
          value: b.macd,
          color: b.macd >= 0 ? "rgba(242, 54, 69, 0.75)" : "rgba(8, 153, 129, 0.75)",
        }))
      );
      dif.setData(bars.map((b) => ({ time: b.iso as Time, value: b.dif })));
      dea.setData(bars.map((b) => ({ time: b.iso as Time, value: b.dea })));
    }

    if (bars.length <= 130) {
      chart.timeScale().fitContent();
    } else {
      chart.timeScale().setVisibleLogicalRange({
        from: Math.max(0, bars.length - 115),
        to: bars.length + 3,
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
      chart.applyOptions({ width: host.clientWidth, height: host.clientHeight || 420 });
      window.requestAnimationFrame(drawChipOverlay);
    });
    ro.observe(host);
    const raf = window.requestAnimationFrame(drawChipOverlay);

    return () => {
      window.cancelAnimationFrame(raf);
      ro.disconnect();
      priceLinesRef.current = [];
      candleRef.current = null;
      chart.remove();
      chartRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [period, bars, showMA, showBoll, subIndicator, opticTheme]);

  // Update trigger / stop / target price lines, DNA markers & sandbox overlay cleanly
  useEffect(() => {
    if (period === "intraday") return;
    const candle = candleRef.current;
    if (!candle) return;
    for (const pl of priceLinesRef.current) candle.removePriceLine(pl);
    priceLinesRef.current = [];

    if (trigPrice > 0) {
      priceLinesRef.current.push(
        candle.createPriceLine({
          price: trigPrice,
          color: "#f59e0b",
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
          color: "#089981",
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
          color: "#f23645",
          lineWidth: 1,
          lineStyle: LineStyle.Dashed,
          axisLabelVisible: true,
          title: `止盈目标 ${targetPrice.toFixed(2)}`,
        })
      );
    }

    // Native K-Line DNA Markers (板 / 炸 / 真席买 / 游资出) on Daily K-Line
    if (period === "day" && showMarkers && markers.length > 0) {
      const barDateSet = new Set(bars.map((b) => b.iso));
      const tvMarkers: SeriesMarker<Time>[] = markers
        .filter((m) => barDateSet.has(m.date))
        .map((m) => {
          if (m.kind === "lhb_buy") {
            return {
              time: m.date as Time,
              position: "belowBar",
              shape: "arrowUp",
              color: "#f59e0b",
              text: m.short_label,
            };
          }
          if (m.kind === "lhb_sell") {
            return {
              time: m.date as Time,
              position: "aboveBar",
              shape: "arrowDown",
              color: "#c084fc",
              text: m.short_label,
            };
          }
          if (m.kind === "zb") {
            return {
              time: m.date as Time,
              position: "aboveBar",
              shape: "square",
              color: "#089981",
              text: "炸",
            };
          }
          return {
            time: m.date as Time,
            position: "aboveBar",
            shape: "circle",
            color: "#f23645",
            text: m.short_label,
          };
        });
      candle.setMarkers(tvMarkers);
    } else {
      candle.setMarkers([]);
    }

    const raf = window.requestAnimationFrame(drawChipOverlay);
    return () => window.cancelAnimationFrame(raf);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [period, bars, trigPrice, stopPrice, targetPrice, showRiskSandbox, showChip, chipBins, showMarkers, markers]);

  return (
    <div
      ref={hostRef}
      className={`relative h-full w-full overflow-hidden ${
        pickMode ? "cursor-crosshair ring-1 ring-inset ring-gold" : ""
      }`}
    >
      {period === "intraday" ? (
        <canvas ref={intradayCanvasRef} className="block h-full w-full cursor-crosshair" />
      ) : (
        <canvas ref={overlayRef} className="pointer-events-none absolute inset-0 z-10 h-full w-full" />
      )}
      {pickMode && period !== "intraday" && (
        <div className="pointer-events-none absolute left-3 top-2 z-20 rounded bg-gold px-2 py-0.5 text-[11px] font-semibold text-slate-950">
          点击 K 线任意价位设置「{pickMode === "trig" ? "到价低吸提醒" : "破位止损提醒"}」（按 ESC 取消）
        </div>
      )}
    </div>
  );
}

"use client";

import { followChartType } from "@/lib/chartType";
import { ChartCandlestick, RotateCcw } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  ColorType,
  CrosshairMode,
  createChart,
  LineStyle,
  TickMarkType,
  type AutoscaleInfo,
  type IChartApi,
  type IPriceLine,
  type MouseEventParams,
  type ISeriesApi,
  type Time,
} from "lightweight-charts";
import type { ApiUsBarItem, ApiUsGexStructureResponse } from "@pgc-ai/api-contract";
import { BarInspection } from "./BarInspection";
import { getThemeColors } from "@/lib/themeColors";
import { normalizeUsBarsForChart } from "@/lib/usOptionsHelpers";
import { useTerminalStore } from "@/stores/useTerminalStore";

interface UsUnderlyingKlineChartProps {
  area: "stocks" | "options" | "preview";
  symbol: string;
  period: "day" | "intraday" | "week";
  bars: ApiUsBarItem[];
  structure: ApiUsGexStructureResponse | null;
  showGexOverlay: boolean;
  located?: number | null;
  liveTick?: { price: number; symbol?: string } | null;
  unavailableReason?: string | null;
  loading: boolean;
}

export function UsUnderlyingKlineChart({
  area,
  symbol,
  period,
  bars,
  structure,
  showGexOverlay,
  located = null,
  liveTick,
  unavailableReason,
  loading,
}: UsUnderlyingKlineChartProps) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);

  const places = useTerminalStore((s) => s.places);
  const position = ["us", area, symbol, period].join("/");
  const [reading, setReading] = useState<{ index: number; right: boolean } | null>(null);
  const hostRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const priceLinesRef = useRef<IPriceLine[]>([]);

  const normalizedBars = useMemo(() => normalizeUsBarsForChart(bars, period), [bars, period]);

  useEffect(() => {
    const host = hostRef.current;
    if (!host || normalizedBars.length === 0) return;

    setReading(null);
    const pal = getThemeColors(opticTheme, colorScheme);
    const width = Math.max(240, host.clientWidth);
    const height = Math.max(150, host.clientHeight);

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
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderVisible: false },
      timeScale: {
        borderVisible: false,
        timeVisible: period === "intraday",
        secondsVisible: false,
        tickMarkFormatter: (time: Time, unit: TickMarkType) => {
          const date =
            typeof time === "object"
              ? new Date(Date.UTC(time.year, time.month - 1, time.day))
              : new Date(typeof time === "number" ? time * 1000 : time);
          if (!Number.isFinite(date.valueOf())) return null;
          const iso = date.toISOString();
          if (unit === TickMarkType.Year) return iso.slice(0, 4);
          if (unit === TickMarkType.Time || unit === TickMarkType.TimeWithSeconds) return iso.slice(11, 16);
          return iso.slice(5, 10).replace("-", "/");
        },
      },
    });
    const stopType = followChartType(chart, host);
    chartRef.current = chart;

    const candle = chart.addCandlestickSeries({
      lastValueVisible: false,
      upColor: pal.up,
      downColor: pal.down,
      borderUpColor: pal.up,
      borderDownColor: pal.down,
      wickUpColor: pal.up,
      wickDownColor: pal.down,
    });
    candle.priceScale().applyOptions({ scaleMargins: { top: 0.14, bottom: 0.25 } });
    candle.setData(
      normalizedBars.map((b) => ({
        time: b.time as Time,
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close,
      }))
    );
    candleRef.current = candle;

    const volSeries = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "sub",
      priceLineVisible: false,
      lastValueVisible: false,
    });
    chart.priceScale("sub").applyOptions({ scaleMargins: { top: 0.78, bottom: 0 } });
    volSeries.setData(
      normalizedBars.map((b) => ({
        time: b.time as Time,
        value: b.volume,
        color: b.close >= b.open ? pal.upRgba(0.52) : pal.downRgba(0.52),
      }))
    );

    const scale = chart.timeScale();
    const dates = normalizedBars.map((b) => ({ iso: String(b.time) }));
    const saved = places.chart(position, dates);
    const restore = () => {
      if (saved) scale.setVisibleLogicalRange(saved);
      else scale.fitContent();
    };
    let waiting = !host.clientWidth || !host.clientHeight;
    if (!waiting) restore();
    const crosshair = (event: MouseEventParams) => {
      if (!event.point || event.logical == null || !normalizedBars[Number(event.logical)]) {
        setReading(null);
        return;
      }
      const right = event.point.x < (host.clientWidth - 48) / 2;
      const index = Number(event.logical);
      setReading((prev) => (prev?.index === index && prev.right === right ? prev : { index, right }));
    };
    chart.subscribeCrosshairMove(crosshair);

    const ro = new ResizeObserver(() => {
      if (host.clientWidth > 0 && host.clientHeight > 0) {
        chart.applyOptions({ width: host.clientWidth, height: host.clientHeight });
        if (waiting) {
          waiting = false;
          restore();
        }
      }
    });
    ro.observe(host);

    return () => {
      ro.disconnect();
      chart.unsubscribeCrosshairMove(crosshair);
      if (!waiting) places.saveChart(position, dates, scale.getVisibleLogicalRange());
      priceLinesRef.current = [];
      candleRef.current = null;
      stopType();
      chart.remove();
      chartRef.current = null;
    };
  }, [symbol, period, normalizedBars, opticTheme, colorScheme, position, places]);

  useEffect(() => {
    const candle = candleRef.current;
    if (!candle) return;
    for (const pl of priceLinesRef.current) {
      candle.removePriceLine(pl);
    }
    priceLinesRef.current = [];

    const pal = getThemeColors(opticTheme, colorScheme);
    const lines = new Map<number, { color: string; lineStyle: LineStyle; title: string }>();
    function wall(price: number | null | undefined, color: string, lineStyle: LineStyle, title: string) {
      if (!price || price <= 0 || !Number.isFinite(price)) return;
      const previous = lines.get(price);
      lines.set(price, { color, lineStyle, title: previous ? previous.title + " · " + title : title });
    }

    if (showGexOverlay && structure) {
      wall(structure.call_wall, pal.up, LineStyle.Dashed, "Call墙");
      wall(structure.put_wall, pal.down, LineStyle.Dashed, "Put墙");
      wall(structure.zero_gamma_flip, pal.purple, LineStyle.Dotted, "净敞口换向");
      wall(structure.max_pain, pal.gold, LineStyle.Solid, "最大痛点");
    }
    if (located && located > 0 && Number.isFinite(located)) {
      lines.set(located, {
        color: pal.optic,
        lineStyle: LineStyle.Solid,
        title: lines.get(located)?.title ?? "行权价",
      });
    }
    for (const [price, line] of lines) {
      priceLinesRef.current.push(
        candle.createPriceLine({ price, ...line, lineWidth: 1, axisLabelVisible: true })
      );
    }
  }, [structure, showGexOverlay, located, opticTheme, colorScheme, normalizedBars, position, places]);

  // Include the requested level even when it sits beyond the candles. Keep the user's time range intact.
  useEffect(() => {
    const candle = candleRef.current;
    if (!candle) return;
    candle.applyOptions({
      autoscaleInfoProvider: (original: () => AutoscaleInfo | null) => {
        const info = original();
        if (!info || !located || located <= 0 || !Number.isFinite(located)) return info;
        return {
          ...info,
          priceRange: {
            minValue: Math.min(info.priceRange.minValue, located),
            maxValue: Math.max(info.priceRange.maxValue, located),
          },
        };
      },
    });
  }, [located, opticTheme, colorScheme, normalizedBars, position, places]);

  // The last historical candle and the latest trade need not share a session.
  useEffect(() => {
    const candle = candleRef.current;
    if (
      !candle ||
      !liveTick ||
      !(liveTick.price > 0) ||
      !Number.isFinite(liveTick.price) ||
      liveTick.symbol !== symbol
    )
      return;
    const guide = candle.createPriceLine({
      price: liveTick.price,
      color: getThemeColors(opticTheme, colorScheme).optic,
      lineWidth: 1,
      lineStyle: LineStyle.Dotted,
      axisLabelVisible: true,
      title: "最新",
    });
    return () => {
      if (candleRef.current === candle) candle.removePriceLine(guide);
    };
  }, [liveTick, symbol, normalizedBars, opticTheme, colorScheme, period, position, places]);

  if (normalizedBars.length === 0) {
    return (
      <div className="pgc-optic-grid flex h-full w-full flex-col items-center justify-center gap-2 bg-rail px-4 text-center text-xs text-ink2">
        <ChartCandlestick size={28} strokeWidth={1.5} />
        <span role="status">
          {loading
            ? "读取行情…"
            : unavailableReason === "missing_api_key"
              ? "暂未开通标的行情"
              : `暂无 ${symbol} ${period === "intraday" ? "分时" : "K线"}数据`}
        </span>
      </div>
    );
  }

  const current = reading && normalizedBars[reading.index];
  const clearReading = () => {
    setReading(null);
    chartRef.current?.clearCrosshairPosition();
  };
  return (
    <div className="group/chart relative h-full w-full overflow-hidden" onMouseLeave={clearReading}>
      <div
        ref={hostRef}
        role="group"
        aria-label={symbol + " 行情图，左右键逐根查看"}
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.key === "Escape" && reading) {
            e.stopPropagation();
            clearReading();
          }
          if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
          e.preventDefault();
          e.stopPropagation();
          const last = normalizedBars.length - 1;
          const range = chartRef.current?.timeScale().getVisibleLogicalRange();
          const index = reading
            ? Math.min(last, Math.max(0, reading.index + (e.key === "ArrowLeft" ? -1 : 1)))
            : Math.max(0, Math.min(last, Math.floor(range?.to ?? last)));
          if (range && (index < range.from || index > range.to)) {
            const offset = index < range.from ? index - range.from - 1 : index - range.to + 1;
            chartRef.current
              ?.timeScale()
              .setVisibleLogicalRange({ from: range.from + offset, to: range.to + offset });
          }
          const bar = normalizedBars[index];
          if (candleRef.current)
            chartRef.current?.setCrosshairPosition(bar.close, bar.time, candleRef.current);
          setReading({ index, right: range ? index < (range.from + range.to) / 2 : false });
        }}
        onBlur={clearReading}
        className="h-full w-full overflow-hidden focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-optic"
      />
      {current && <BarInspection bar={current} right={reading.right} />}
      <button
        type="button"
        aria-label="还原行情图缩放"
        title="还原行情图缩放"
        className="absolute left-2 top-1.5 z-10 grid size-7 place-items-center rounded-subtle bg-panel/90 text-ink2 shadow-sm transition-opacity hover:text-optic sm:opacity-0 sm:group-hover/chart:opacity-100 sm:focus-visible:opacity-100"
        onClick={() => {
          clearReading();
          chartRef.current?.timeScale().fitContent();
        }}
      >
        <RotateCcw size={14} />
      </button>
    </div>
  );
}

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
  type Time,
} from "lightweight-charts";
import type { ApiUsBarItem, ApiUsGexStructureResponse } from "@pgc-ai/api-contract";
import { getThemeColors } from "@/lib/themeColors";
import { normalizeUsBarsForChart } from "@/lib/usOptionsHelpers";
import { useTerminalStore } from "@/stores/useTerminalStore";

interface UsUnderlyingKlineChartProps {
  symbol: string;
  period: "day" | "intraday" | "week";
  bars: ApiUsBarItem[];
  structure: ApiUsGexStructureResponse | null;
  showGexOverlay: boolean;
}

export function UsUnderlyingKlineChart({
  symbol,
  period,
  bars,
  structure,
  showGexOverlay,
}: UsUnderlyingKlineChartProps) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);

  const hostRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const priceLinesRef = useRef<IPriceLine[]>([]);

  const normalizedBars = useMemo(
    () => normalizeUsBarsForChart(bars, period),
    [bars, period]
  );

  useEffect(() => {
    const host = hostRef.current;
    if (!host || normalizedBars.length === 0) return;

    const pal = getThemeColors(opticTheme, colorScheme);
    const width = Math.max(240, host.clientWidth);
    const height = Math.max(150, host.clientHeight);

    const chart = createChart(host, {
      width,
      height,
      layout: {
        background: { type: ColorType.Solid, color: pal.chartBg },
        textColor: pal.axisText,
        fontFamily: "'JetBrains Mono', monospace",
        fontSize: 10.5,
      },
      grid: {
        vertLines: { color: pal.grid },
        horzLines: { color: pal.grid },
      },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: pal.frameStroke },
      timeScale: {
        borderColor: pal.frameStroke,
        timeVisible: period === "intraday",
        secondsVisible: false,
      },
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
    candle.priceScale().applyOptions({ scaleMargins: { top: 0.08, bottom: 0.24 } });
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
    });
    chart.priceScale("sub").applyOptions({ scaleMargins: { top: 0.78, bottom: 0 } });
    volSeries.setData(
      normalizedBars.map((b) => ({
        time: b.time as Time,
        value: b.volume,
        color: b.close >= b.open ? pal.upRgba(0.52) : pal.downRgba(0.52),
      }))
    );

    chart.timeScale().fitContent();

    const ro = new ResizeObserver(() => {
      if (host.clientWidth > 0 && host.clientHeight > 0) {
        chart.applyOptions({ width: host.clientWidth, height: host.clientHeight });
      }
    });
    ro.observe(host);

    return () => {
      ro.disconnect();
      priceLinesRef.current = [];
      candleRef.current = null;
      chart.remove();
      chartRef.current = null;
    };
  }, [symbol, period, normalizedBars, opticTheme, colorScheme]);

  useEffect(() => {
    const candle = candleRef.current;
    if (!candle) return;
    for (const pl of priceLinesRef.current) {
      candle.removePriceLine(pl);
    }
    priceLinesRef.current = [];

    if (!showGexOverlay || !structure) return;
    const pal = getThemeColors(opticTheme, colorScheme);

    const addWall = (price: number | null | undefined, color: string, style: LineStyle, title: string) => {
      if (typeof price !== "number" || !Number.isFinite(price) || price <= 0) return;
      priceLinesRef.current.push(
        candle.createPriceLine({
          price,
          color,
          lineWidth: 1,
          lineStyle: style,
          axisLabelVisible: true,
          title,
        })
      );
    };

    addWall(structure.call_wall, pal.up, LineStyle.Dashed, `Call阻力 ${structure.call_wall?.toFixed(1)}`);
    addWall(structure.put_wall, pal.down, LineStyle.Dashed, `Put支撑 ${structure.put_wall?.toFixed(1)}`);
    addWall(structure.zero_gamma_flip, pal.purple, LineStyle.Dotted, `零Gamma ${structure.zero_gamma_flip?.toFixed(1)}`);
    addWall(structure.max_pain, pal.gold, LineStyle.Solid, `最大痛点 ${structure.max_pain?.toFixed(1)}`);
  }, [structure, showGexOverlay, opticTheme, colorScheme, normalizedBars]);

  if (normalizedBars.length === 0) {
    return (
      <div className="flex h-full w-full items-center justify-center rounded-lg border border-hairline bg-panel text-xs text-ink2">
        暂无 {symbol} K线数据
      </div>
    );
  }

  return <div ref={hostRef} className="h-full w-full overflow-hidden rounded-lg border border-hairline" />;
}

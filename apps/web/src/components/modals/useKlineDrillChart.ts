"use client";

import { followChartType } from "@/lib/chartType";
import { useEffect, useRef } from "react";
import {
  ColorType,
  CrosshairMode,
  createChart,
  type IChartApi,
  type ISeriesApi,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import { getThemeColors } from "@/lib/themeColors";
import type { ColorScheme, DrillPackPayload, OpticTheme, UniversalKlineBar } from "@/types/terminal";
import { syntheticTimeAt, type DrillTradeRecord } from "./klineDrillUtils";

export function useKlineDrillChart(opts: {
  open: boolean;
  pack: DrillPackPayload | null;
  visibleBars: UniversalKlineBar[];
  blindMode: boolean;
  trades: DrillTradeRecord[];
  opticTheme: OpticTheme;
  colorScheme: ColorScheme;
}) {
  const { open, pack, visibleBars, blindMode, trades, opticTheme, colorScheme } = opts;
  const chartHostRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const ma5Ref = useRef<ISeriesApi<"Line"> | null>(null);
  const ma10Ref = useRef<ISeriesApi<"Line"> | null>(null);
  const ma20Ref = useRef<ISeriesApi<"Line"> | null>(null);
  const volRef = useRef<ISeriesApi<"Histogram"> | null>(null);

  useEffect(() => {
    if (!open || !pack) return;
    const host = chartHostRef.current;
    if (!host) return;

    const pal = getThemeColors(opticTheme, colorScheme);
    const chart = createChart(host, {
      width: host.clientWidth || 760,
      height: host.clientHeight || 420,
      layout: {
        background: { type: ColorType.Solid, color: pal.chartBg },
        textColor: pal.axisText,
      },
      grid: {
        vertLines: { color: pal.grid },
        horzLines: { color: pal.grid },
      },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: pal.frameStroke },
      timeScale: { borderColor: pal.frameStroke },
    });
    const stopType = followChartType(chart, host);

    const candle = chart.addCandlestickSeries({
      upColor: pal.up,
      downColor: pal.down,
      borderUpColor: pal.up,
      borderDownColor: pal.down,
      wickUpColor: pal.up,
      wickDownColor: pal.down,
    });
    candle.priceScale().applyOptions({ scaleMargins: { top: 0.08, bottom: 0.26 } });

    const ma5 = chart.addLineSeries({ color: pal.optic, lineWidth: 1, priceLineVisible: false });
    const ma10 = chart.addLineSeries({ color: pal.gold, lineWidth: 1, priceLineVisible: false });
    const ma20 = chart.addLineSeries({ color: pal.purple, lineWidth: 1, priceLineVisible: false });
    const vol = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "sub",
      priceLineVisible: false,
    });
    chart.priceScale("sub").applyOptions({ scaleMargins: { top: 0.78, bottom: 0 } });

    chartRef.current = chart;
    candleRef.current = candle;
    ma5Ref.current = ma5;
    ma10Ref.current = ma10;
    ma20Ref.current = ma20;
    volRef.current = vol;

    const ro = new ResizeObserver(() => {
      if (host.clientWidth > 0 && host.clientHeight > 0) {
        chart.applyOptions({ width: host.clientWidth, height: host.clientHeight });
      }
    });
    ro.observe(host);

    return () => {
      ro.disconnect();
      candleRef.current = null;
      ma5Ref.current = null;
      ma10Ref.current = null;
      ma20Ref.current = null;
      volRef.current = null;
      stopType();
      chart.remove();
      chartRef.current = null;
    };
  }, [open, pack, opticTheme, colorScheme]);

  useEffect(() => {
    if (!pack || !candleRef.current || !ma5Ref.current || !ma10Ref.current || !ma20Ref.current || !volRef.current) {
      return;
    }
    const pal = getThemeColors(opticTheme, colorScheme);
    const timeOf = (b: UniversalKlineBar, i: number) =>
      (blindMode ? syntheticTimeAt(i) : b.iso) as Time;

    candleRef.current.setData(
      visibleBars.map((b, i) => ({ time: timeOf(b, i), open: b.o, high: b.h, low: b.l, close: b.c }))
    );
    ma5Ref.current.setData(visibleBars.map((b, i) => ({ time: timeOf(b, i), value: b.ma5 })));
    ma10Ref.current.setData(visibleBars.map((b, i) => ({ time: timeOf(b, i), value: b.ma10 })));
    ma20Ref.current.setData(visibleBars.map((b, i) => ({ time: timeOf(b, i), value: b.ma20 })));
    volRef.current.setData(
      visibleBars.map((b, i) => ({
        time: timeOf(b, i),
        value: b.turnoverYi,
        color: b.c >= b.o ? pal.upRgba(0.55) : pal.downRgba(0.55),
      }))
    );

    const tvMarkers: SeriesMarker<Time>[] = trades
      .filter((t) => t.idx < visibleBars.length)
      .map((t) => ({
        time: timeOf(visibleBars[t.idx], t.idx),
        position: t.side === "BUY" ? "belowBar" : "aboveBar",
        shape: t.side === "BUY" ? "arrowUp" : "arrowDown",
        color: t.side === "BUY" ? pal.gold : pal.optic,
        text:
          t.side === "BUY"
            ? "买"
            : `卖${t.pnlPct !== undefined ? (t.pnlPct >= 0 ? "+" : "") + t.pnlPct.toFixed(0) + "%" : ""}`,
      }));
    candleRef.current.setMarkers(tvMarkers);
    chartRef.current?.timeScale().fitContent();
  }, [pack, visibleBars, blindMode, trades, opticTheme, colorScheme]);

  return chartHostRef;
}

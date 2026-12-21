"use client";

import { followChartType } from "@/lib/chartType";
import { useEffect, useRef, useState } from "react";
import { ColorType, createChart, CrosshairMode, type Time, type UTCTimestamp } from "lightweight-charts";
import type { Reading } from "@/components/workstation/copilotReading";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { getThemeColors } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";

const stamp = (iso: string) => (Date.parse(iso) / 1000) as UTCTimestamp;

/** Use the same consecutive observations as the range and moving average commentary. */
export function ResearchHistory({ reading }: { reading: Reading }) {
  const { days, closed } = reading;
  const host = useRef<HTMLDivElement>(null);
  const highlight = useRef<((i: number) => void) | null>(null);
  const theme = useTerminalStore((s) => s.opticTheme);
  const scheme = useTerminalStore((s) => s.colorScheme);
  const [focus, setFocus] = useState<number | null>(null);
  const [candles, setCandles] = useState(false);
  const last = days.length - 1;
  const index = focus != null && days[focus] ? focus : last;
  const row = days[index];
  const pct = row?.prev > 0 ? (row.c / row.prev - 1) * 100 : null;

  useEffect(() => {
    const cell = host.current;
    if (!cell || days.length < 2) return;
    setFocus(null);
    const pal = getThemeColors(theme, scheme);
    const chart = createChart(cell, {
      width: cell.clientWidth,
      height: cell.clientHeight,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: pal.ink2 },
      crosshair: {
        mode: CrosshairMode.Normal,
        horzLine: { visible: false, labelVisible: false },
        vertLine: { color: pal.ink2, labelVisible: false },
      },
      timeScale: { visible: false, fixLeftEdge: true, fixRightEdge: true },
      rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.06, bottom: 0.32 } },
      grid: { vertLines: { visible: false }, horzLines: { visible: false } },
      handleScroll: false,
      handleScale: false,
      localization: { locale: "zh-CN" },
    });
    const stopType = followChartType(chart, cell);
    const series = candles
      ? chart.addCandlestickSeries({
          upColor: pal.up,
          downColor: pal.down,
          wickUpColor: pal.up,
          wickDownColor: pal.down,
          borderVisible: false,
          priceLineVisible: false,
          lastValueVisible: false,
        })
      : chart.addAreaSeries({
          lineColor: "#38BDF8",
          topColor: "rgba(56,189,248,.22)",
          bottomColor: "rgba(56,189,248,.01)",
          lineWidth: 2,
          priceLineVisible: false,
          lastValueVisible: false,
        });
    series.setData(
      days.map((d) => ({ time: stamp(d.iso), value: d.c, open: d.o, close: d.c, high: d.h, low: d.l }))
    );
    const traded = chart.addHistogramSeries({
      priceScaleId: "amount",
      priceLineVisible: false,
      lastValueVisible: false,
    });
    traded.priceScale().applyOptions({ scaleMargins: { top: 0.78, bottom: 0.01 } });
    traded.setData(
      days
        .filter((d) => Number.isFinite(d.turnoverYi) && d.turnoverYi > 0)
        .map((d) => ({
          time: stamp(d.iso),
          value: d.turnoverYi,
          color: (d.c >= d.o ? pal.up : pal.down) + "8c",
        }))
    );
    const move = ({ time }: { time?: Time }) => {
      const i = days.findIndex((d) => stamp(d.iso) === time);
      setFocus(i < 0 ? null : i);
    };
    highlight.current = (i) => {
      if (days[i]) chart.setCrosshairPosition(days[i].c, stamp(days[i].iso), series);
      else chart.clearCrosshairPosition();
    };
    chart.subscribeCrosshairMove(move);
    chart.timeScale().fitContent();
    const observer = new ResizeObserver(() => {
      if (!cell.clientWidth || !cell.clientHeight) return;
      chart.resize(cell.clientWidth, cell.clientHeight);
      chart.timeScale().fitContent();
    });
    observer.observe(cell);
    return () => {
      observer.disconnect();
      highlight.current = null;
      chart.unsubscribeCrosshairMove(move);
      stopType();
      chart.remove();
    };
  }, [theme, scheme, days, candles]);

  if (days.length < 2) return null;
  const set = (i: number) => {
    const pos = Math.max(0, Math.min(last, i));
    setFocus(pos);
    highlight.current?.(pos);
  };
  const label = index < last || closed ? "收" : "快照";
  return (
    <section className="mt-3 rounded-card bg-rail px-3 pt-2">
      <div className="mb-1 flex flex-wrap items-center gap-2 text-[11px] text-ink2">
        <span className="font-mono-num">{row.iso.slice(5)}</span>
        <span>
          {label} <b className="font-mono-num text-ink1">{fmtPrice(row.c)}</b>
        </span>
        {pct !== null && (
          <b className={"font-mono-num " + (pct > 0 ? "text-up" : pct < 0 ? "text-down" : "")}>
            {fmtPct(pct)}
          </b>
        )}
        {row.turnoverYi > 0 && (
          <span>
            成交 <b className="font-mono-num">{fmtPrice(row.turnoverYi)}</b> 亿
          </span>
        )}
        <button
          type="button"
          aria-pressed={candles}
          className="desk-button ml-auto text-xs"
          onClick={() => setCandles((v) => !v)}
        >
          {candles ? "切换走势" : "切换日线"}
        </button>
      </div>
      <div
        ref={host}
        tabIndex={0}
        role="slider"
        aria-label="逐日查看量价"
        aria-valuemin={1}
        aria-valuemax={days.length}
        aria-valuenow={index + 1}
        aria-valuetext={row.iso + " " + label + " " + fmtPrice(row.c)}
        className="h-[clamp(88px,12vh,142px)]"
        onKeyDown={(e) => {
          if (!["ArrowRight", "ArrowLeft", "Home", "End"].includes(e.key)) return;
          e.stopPropagation();
          e.preventDefault();
          set(e.key === "Home" ? 0 : e.key === "End" ? last : index + (e.key === "ArrowRight" ? 1 : -1));
        }}
        onBlur={() => {
          setFocus(null);
          highlight.current?.(-1);
        }}
      />
      <div className="font-mono-num flex justify-between py-1.5 text-[10px] text-ink2">
        <time>{days[0].iso.slice(5)}</time>
        <span>近 {days.length} 日</span>
        <time>{days[last].iso.slice(5)}</time>
      </div>
    </section>
  );
}

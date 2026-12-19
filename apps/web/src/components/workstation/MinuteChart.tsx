"use client";

import { planLines } from "./planLines";
import type { TacticalLevels } from "./tacticalModel";
import { followChartType } from "@/lib/chartType";
import { useEffect, useMemo, useRef, useState } from "react";
import { Clock3 } from "lucide-react";
import { ColorType, createChart, CrosshairMode, type UTCTimestamp } from "lightweight-charts";
import { fmtPrice, fmtPct } from "@/lib/formatters";
import { getThemeColors } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { IntradayBarPoint, UniversalKlineResponse } from "@/types/terminal";

export function minuteSegments(day: string, points: IntradayBarPoint[]) {
  const start = Date.parse(day + "T00:00:00Z") / 1000;
  if (!Number.isFinite(start)) return [];
  const groups: { time: UTCTimestamp; bar: IntradayBarPoint }[][] = [];
  let last = -1;
  for (const bar of points) {
    if (!/^\d\d:[0-5]\d$/.test(bar.time) || ![bar.price, bar.vwap].every((n) => n > 0 && Number.isFinite(n)))
      continue;
    const [h, m] = bar.time.split(":").map(Number);
    const minute = h * 60 + m;
    if (minute <= last || !((minute >= 570 && minute <= 690) || (minute >= 780 && minute <= 900))) continue;
    if (!groups.length || minute !== last + 1) groups.push([]);
    groups[groups.length - 1].push({ time: (start + minute * 60) as UTCTimestamp, bar });
    last = minute;
  }
  return groups;
}

export function MinuteChart({ data, levels, onReturn }: {
  data: UniversalKlineResponse; levels?: TacticalLevels; onReturn?: () => void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const theme = useTerminalStore((s) => s.opticTheme);
  const scheme = useTerminalStore((s) => s.colorScheme);
  const setPeriod = useTerminalStore((s) => s.setKlinePeriod);
  const [hover, setHover] = useState<IntradayBarPoint | null>(null);
  const day = data.latest_trade_date ?? "";
  const groups = useMemo(() => minuteSegments(day, data.intraday_bars), [day, data.intraday_bars]);
  const enabled = data.intraday_available && groups.length > 0;
  useEffect(() => {
    setHover(null);
    const target = host.current;
    if (!enabled || !target) return;
    const colors = getThemeColors(theme, scheme);
    const chart = createChart(target, {
      width: target.clientWidth,
      height: target.clientHeight,
      layout: { background: { type: ColorType.Solid, color: colors.chartBg }, textColor: colors.ink2 },
      grid: { vertLines: { color: colors.grid }, horzLines: { color: colors.grid } },
      crosshair: { mode: CrosshairMode.Normal },
      timeScale: { timeVisible: true, secondsVisible: false, borderVisible: false },
      rightPriceScale: { borderVisible: false },
      localization: { locale: "zh-CN" },
    });
    const stopType = followChartType(chart, target);
    const lookup = new Map<number, IntradayBarPoint>();
    // Each gap starts a new line. An isolated minute remains a single point.
    for (const segment of groups) {
      for (const { time, bar } of segment) lookup.set(time, bar);
      for (const key of ["price", "vwap"] as const) {
        const series = chart.addLineSeries({
          color: key === "price" ? "#38BDF8" : "#F59E0B",
          lineWidth: key === "price" ? 2 : 1,
          priceLineVisible: false,
          lastValueVisible: false,
          pointMarkersVisible: segment.length === 1,
          pointMarkersRadius: 2,
        });
        if (levels && key === "price" && segment === groups[0]) {
          for (const [price, color, title, lineStyle] of planLines(levels, colors)) {
            if (price > 0 && Number.isFinite(price))
              series.createPriceLine({ price, color, title, lineStyle, lineWidth: 1, axisLabelVisible: true });
          }
        }
        series.setData(segment.map(({ time, bar }) => ({ time, value: bar[key] })));
      }
    }
    const hoverAt = ({ time }: { time?: import("lightweight-charts").Time }) =>
      setHover(typeof time === "number" ? (lookup.get(time) ?? null) : null);
    chart.subscribeCrosshairMove(hoverAt);
    chart.timeScale().fitContent();
    const observer = new ResizeObserver(() => {
      if (target.clientWidth && target.clientHeight) {
        chart.resize(target.clientWidth, target.clientHeight);
        chart.timeScale().fitContent();
      }
    });
    observer.observe(target);
    return () => {
      observer.disconnect();
      chart.unsubscribeCrosshairMove(hoverAt);
      stopType();
      chart.remove();
    };
  }, [groups, enabled, theme, scheme, levels]);
  const point = hover ?? groups.at(-1)?.at(-1)?.bar;
  if (!enabled || !point)
    return (
      <div className="flex flex-1 flex-col items-center justify-center gap-3 px-5 text-center text-xs text-ink2">
        <Clock3 size={26} strokeWidth={1.5} />
        <strong className="text-sm text-ink1">{day} 暂无可核对的分时记录</strong>
        <p>需要同一交易日的分钟价和均价。可先查看日线走势。</p>
        <button className="desk-button bg-subtle !text-optic" onClick={onReturn ?? (() => setPeriod("day"))}>
          返回日K
        </button>
      </div>
    );
  return (
    <>
      <div className="font-mono-num flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2 text-xs text-ink2">
        <time>
          {day} {point.time}
        </time>
        <span className="text-optic">分时价 {fmtPrice(point.price)}</span>
        <span className="text-gold">均价 {fmtPrice(point.vwap)}</span>
        {point.pct != null && (
          <span className={point.pct < 0 ? "text-down" : point.pct > 0 ? "text-up" : ""}>
            {fmtPct(point.pct)}
          </span>
        )}
      </div>
      <div ref={host} className="min-h-0 flex-1 overflow-hidden" aria-label="当日分时价与均价" />
      <footer className="px-4 py-2 text-xs text-ink2">
        导入的分时快照 · {data.intraday_bars.length} 个观测点 · 缺失时段断开
      </footer>
    </>
  );
}

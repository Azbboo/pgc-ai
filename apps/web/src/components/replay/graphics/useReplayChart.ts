import { followChartType } from "@/lib/chartType";
import { useLayoutEffect, useRef, useState } from "react";
import {
  ColorType,
  CrosshairMode,
  LineStyle,
  createChart,
  type IChartApi,
  type MouseEventParams,
  type Time,
} from "lightweight-charts";
import { getThemeColors, type ThemePalette } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { shortDate } from "./series";

interface Row {
  time: string;
  index: number;
}
export interface Plot<T> {
  load: (rows: T[]) => void;
  locate: (row: T) => void;
  resize?: (pane: number) => void;
  paint: () => void;
  padding: number;
}
type Builder<T> = (chart: IChartApi, colors: ThemePalette) => Plot<T>;

function tick(t: Time) {
  if (typeof t === "string") return shortDate(t);
  if (typeof t === "number") return shortDate(new Date(t * 1000).toISOString());
  return [t.month, t.day].map((n) => String(n).padStart(2, "0")).join("/");
}

function mount(host: HTMLDivElement, colors: ThemePalette) {
  const css = getComputedStyle(host);
  const muted = css.getPropertyValue("--replay-muted").trim() || colors.axisText;
  const guide = {
    color: colors.crosshair,
    style: LineStyle.Dashed,
    labelBackgroundColor: colors.isLight ? "#455871" : "#364d68",
  };
  return createChart(host, {
    width: host.clientWidth,
    height: host.clientHeight,
    layout: {
      background: { type: ColorType.Solid, color: "transparent" },
      textColor: muted,
    },
    grid: { vertLines: { visible: false }, horzLines: { color: colors.grid } },
    localization: { locale: "zh-CN", dateFormat: "yyyy/MM/dd" },
    rightPriceScale: {
      borderVisible: false,
      entireTextOnly: true,
      scaleMargins: { top: 0.11, bottom: 0.13 },
    },
    timeScale: { borderVisible: false, minBarSpacing: 1, tickMarkFormatter: tick },
    crosshair: { mode: CrosshairMode.Normal, vertLine: guide, horzLine: guide },
    handleScroll: false,
    handleScale: false,
  });
}

/** Keep the chart, observers and keyboard focus alive as replay advances frame by frame. */
export function useReplayChart<T extends Row>(
  rows: T[],
  onSeek: (index: number) => void,
  build: Builder<T>,
  playing?: boolean,
  selected?: number | null
) {
  const theme = useTerminalStore((state) => state.opticTheme);
  const colorScheme = useTerminalStore((state) => state.colorScheme);
  const hostRef = useRef<HTMLDivElement>(null);
  const updateRef = useRef<() => void>(null);
  const latest = useRef({ rows, onSeek, playing, selected });
  const [hover, setHover] = useState<T | null>(null);
  useLayoutEffect(() => {
    latest.current = { rows, onSeek, playing, selected };
  }, [rows, onSeek, playing, selected]);

  useLayoutEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const colors = getThemeColors(theme, colorScheme);
    const chart = mount(host, colors);
    const stopType = followChartType(chart, host);
    const plot = build(chart, colors);
    const axis = chart.timeScale();
    let frame = 0;
    let current = -1;
    const paint = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(plot.paint);
    };
    const resize = () => {
      const { clientWidth: w, clientHeight: h } = host;
      if (!w || !h) return;
      chart.resize(w, h, true);
      plot.resize?.(Math.max(1, h - (axis.height() || 26)));
      const end = latest.current.rows.length - 1;
      const padding = end === 0 ? 2 : plot.padding;
      axis.setVisibleLogicalRange({ from: -padding, to: end + padding });
      paint();
    };
    const at = (e: MouseEventParams) => {
      if (e.time == null || e.logical == null) return -1;
      return Math.round(e.logical);
    };
    const show = (index: number) => {
      current = index;
      setHover(latest.current.rows[index] ?? null);
    };
    const follow = (e: MouseEventParams) => {
      if (!latest.current.playing) show(at(e));
    };
    const pick = (e: MouseEventParams) => {
      const row = latest.current.rows[at(e)];
      if (row) latest.current.onSeek(row.index);
    };
    const keys = (e: KeyboardEvent) => {
      const visible = latest.current.rows;
      const last = visible.length - 1;
      if (e.key === "Escape") {
        chart.clearCrosshairPosition();
        show(-1);
        return;
      }
      if (!["ArrowLeft", "ArrowRight", "Enter"].includes(e.key) || latest.current.playing) return;
      e.preventDefault();
      e.stopPropagation();
      const anchor = latest.current.selected;
      const i = current >= 0 ? current : anchor != null && visible[anchor] ? anchor : last;
      if (e.key === "Enter") return latest.current.onSeek(visible[i].index);
      const next = Math.max(0, Math.min(last, i + (e.key === "ArrowLeft" ? -1 : 1)));
      plot.locate(visible[next]);
      show(next);
    };
    updateRef.current = () => {
      chart.clearCrosshairPosition();
      plot.load(latest.current.rows);
      show(-1);
      resize();
    };
    chart.subscribeCrosshairMove(follow);
    chart.subscribeClick(pick);
    axis.subscribeSizeChange(paint);
    host.addEventListener("keydown", keys);
    const observer = new ResizeObserver(resize);
    observer.observe(host);
    return () => {
      updateRef.current = null;
      observer.disconnect();
      host.removeEventListener("keydown", keys);
      axis.unsubscribeSizeChange(paint);
      chart.unsubscribeCrosshairMove(follow);
      chart.unsubscribeClick(pick);
      cancelAnimationFrame(frame);
      stopType();
      chart.remove();
    };
  }, [theme, colorScheme, build]);
  useLayoutEffect(() => {
    updateRef.current?.();
  }, [theme, colorScheme, build, rows]);
  const focus = selected != null && rows[selected] ? rows[selected] : rows[rows.length - 1];
  const active = !playing && hover && rows.includes(hover) ? hover : focus;
  return { hostRef, active };
}

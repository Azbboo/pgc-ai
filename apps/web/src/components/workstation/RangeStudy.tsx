"use client";

import { useEffect, useRef, type RefObject } from "react";
import { markSelection, rememberReading } from "@/stores/studyViewport";
import { calendarState, cnSession } from "@/lib/domesticSession";
import { isLocalDay } from "@/lib/decisionSource";
import { sanitizeAshareBars } from "@/lib/klineHelpers";
import type { IChartApi } from "lightweight-charts";
import { X } from "lucide-react";
import { useStudy } from "@/hooks/useStudy";
import { fmtPrice } from "@/lib/formatters";
import type { UniversalKlineBar, UniversalKlineResponse } from "@/types/terminal";

export type Selection = { days: string[]; add: (iso: string) => void };
export function nextDays(days: string[], day: string) {
  return days.length === 1 ? [days[0], day].sort() : [day];
}
export function validRange(days: string[]) {
  return (
    days.length === 2 &&
    days.every(isLocalDay) &&
    days[1] >= days[0] &&
    Date.parse(days[1]) - Date.parse(days[0]) <= 365 * 86400_000
  );
}

/** A chart can contain a partial final bar. Fixed-date research needs two verified endpoints. */
export function inspectRange(data: UniversalKlineResponse, days: string[], now = new Date()) {
  const frames = sanitizeAshareBars(data.bars);
  const left = frames.findIndex((b) => b.iso === days[0]);
  const right = frames.findIndex((b) => b.iso === days[1]);
  const clock = cnSession(now);
  const issue = (message: string) => ({ frames, message, excerpt: "" });
  if (!days.length) return issue("依次点选起点和终点");
  if (
    data.period !== "day" ||
    data.data_origin === "unavailable" ||
    left < 0 ||
    (days.length > 1 && right < 0)
  )
    return issue("选中日线已变化，请重选");
  if (days.some((day) => calendarState(day) !== "trading")) return issue("选区端点的交易日历待核");
  if (
    days.some(
      (day) => day > clock.day || (day === clock.day && (clock.minute < 905 || !data.is_closed_final))
    )
  )
    return issue("收盘尚待确认，请选更早的交易日");
  if (!frames[left].hasTrades || (right >= 0 && !frames[right].hasTrades))
    return issue("端点没有已核实的成交，请重选");
  if (days.length === 1) return issue("再选一个交易日");
  if (!validRange(days) || right < left) return issue("请核对选区，最长 365 天");
  const count = right - left + 1;
  const traded = frames.slice(left, right + 1).filter((b) => b.hasTrades).length;
  const message = count + " 根日线" + (traded < count ? " · 有成交 " + traded + " 根" : "");
  // Forward-adjusted historical prices can include corporate actions after the selected end.
  const basis = data.adj_applied
    ? "图表为前复权，仅带入日期。按当时未复权记录核对。"
    : days.map((day, i) => day + " 未复权日线价 " + fmtPrice(frames[i === 0 ? left : right].c)).join("　");
  return { frames, message, excerpt: [data.symbol.slice(0, 6), basis, "选中 " + message + "。"].join("　") };
}

export function RangeOverlay({
  selection,
  chart,
  bars,
  paint,
  host,
}: {
  host: RefObject<HTMLDivElement | null>;
  selection: Selection;
  chart: RefObject<IChartApi | null>;
  bars: UniversalKlineBar[];
  paint: RefObject<(() => void) | null>;
}) {
  const el = useRef<HTMLDivElement>(null);
  const last = useRef(selection);
  last.current = selection;
  useEffect(() => {
    // Treat two quick taps as two endpoints, without confusing a pan or pinch with a selection.
    const box = host.current;
    if (!box) return;
    let start: PointerEvent | undefined;
    const reset = () => {
      start = undefined;
    };
    const begin = (event: PointerEvent) => {
      start = event.isPrimary && event.button === 0 ? event : undefined;
    };
    const move = (event: PointerEvent) => {
      if (
        start &&
        (event.pointerId !== start.pointerId ||
          Math.hypot(event.clientX - start.clientX, event.clientY - start.clientY) > 5)
      )
        reset();
    };
    const end = (event: PointerEvent) => {
      move(event);
      const scale = chart.current?.timeScale();
      if (!start || !scale) return;
      reset();
      const rect = box.getBoundingClientRect();
      const x = event.clientX - rect.left,
        y = event.clientY - rect.top;
      if (x < 0 || x >= scale.width() || y < 0 || y >= rect.height - scale.height()) return;
      const logical = scale.coordinateToLogical(x);
      const target = logical == null ? undefined : bars[Math.round(logical)];
      if (target) last.current.add(target.iso);
    };
    box.addEventListener("pointerdown", begin, true);
    box.addEventListener("pointermove", move, true);
    box.addEventListener("pointerup", end, true);
    box.addEventListener("pointercancel", reset, true);
    return () => {
      box.removeEventListener("pointerdown", begin, true);
      box.removeEventListener("pointermove", move, true);
      box.removeEventListener("pointerup", end, true);
      box.removeEventListener("pointercancel", reset, true);
    };
  }, [bars, host, chart]);
  useEffect(() => {
    const indices = selection.days.map((day) => bars.findIndex((b) => b.iso === day));
    const draw = () => {
      const target = el.current;
      const scale = chart.current?.timeScale();
      if (!target || !scale) return;
      target.hidden = true;
      if (!indices.length || indices.includes(-1)) return;
      const x = scale.timeToCoordinate(selection.days[0]);
      const y = scale.timeToCoordinate(selection.days.at(-1)!);
      if (x === null || y === null) return;
      const half = scale.options().barSpacing / 2;
      const left = Math.max(0, x - half),
        right = Math.min(scale.width(), y + half);
      if (!(right > left)) return;
      target.style.left = left + "px";
      target.style.width = right - left + "px";
      target.hidden = false;
    };
    paint.current = draw;
    draw();
    return () => {
      paint.current = null;
    };
  }, [paint, chart, selection.days, bars]);
  return (
    <div
      ref={el}
      hidden
      aria-hidden="true"
      className="pointer-events-none absolute top-0 bottom-6 z-10 rounded border-x border-dashed border-optic bg-optic/15"
    />
  );
}

export function RangeStudy({
  days,
  data,
  reset,
  close,
  update,
}: {
  days: string[];
  data: UniversalKlineResponse;
  reset: () => void;
  close: () => void;
  update: (days: string[]) => void;
}) {
  const study = useStudy();
  const { frames, message, excerpt } = inspectRange(data, days);
  const adjustment = data.adj_applied ? "前复权" : "未复权";
  const submit = () => {
    if (!excerpt) return;
    markSelection(data.symbol, days);
    rememberReading();
    study({
      symbols: [data.symbol],
      focus: data.symbol,
      period: "日线",
      adjustment,
      fromDay: days[0],
      toDay: days[1],
      question: "比较这段时间内的价格、成交与公开消息，核查走强或走弱的依据及反证。",
      source: "看盘选区 · " + data.name,
      excerpt,
      intent: "standard",
    });
  };
  return (
    <div className="mx-2 mb-1 flex shrink-0 flex-wrap items-center gap-1 rounded-lg bg-optic/10 px-2 py-1 text-xs">
      <span aria-live="polite">{message}</span>
      {(["起点", "终点"] as const).map((label, i) => (
        <select
          className="font-mono-num cursor-pointer rounded-lg bg-panel p-1.5"
          key={i}
          aria-label={"选区" + label}
          value={days[i] ?? ""}
          disabled={i === 1 && !days[0]}
          onChange={(e) => update(i === 0 ? [e.target.value] : nextDays([days[0]], e.target.value))}
        >
          <option disabled value="">
            {label}
          </option>
          {frames.map((b) => (
            <option key={b.iso} value={b.iso}>
              {b.iso}
            </option>
          ))}
        </select>
      ))}
      <button className="desk-button ml-auto" disabled={!days.length} onClick={reset}>
        重选
      </button>
      <button className="desk-button !text-optic disabled:opacity-40" disabled={!excerpt} onClick={submit}>
        研究选区
      </button>
      <button className="desk-button" aria-label="取消选区" onClick={close}>
        <X size={14} />
      </button>
    </div>
  );
}

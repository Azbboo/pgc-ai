"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { CalendarDays, ChevronDown, ChevronLeft, ChevronRight, History } from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { RollingDayPulse } from "@/types/terminal";

const WEEKDAYS_CN = ["一", "二", "三", "四", "五", "六", "日"];
const WEEKDAY_LABEL = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];

function getWeekdayCn(iso: string): string {
  const parts = iso.split("-").map(Number);
  if (parts.length !== 3) return "";
  const dt = new Date(parts[0], parts[1] - 1, parts[2]);
  return WEEKDAY_LABEL[dt.getDay()] || "";
}

function monthKey(year: number, monthIdx: number): string {
  return `${year}-${String(monthIdx + 1).padStart(2, "0")}`;
}

/**
 * Institution-Grade Trading Calendar Date Picker:
 * - Compact trigger bar with Prev/Next trading-day flip arrows
 * - Custom dark/light popover (zero native <select>) spanning 60-120 real trading days
 * - Non-trading days (weekends/holidays) visually greyed out & disabled
 * - Real A-share red-up / green-down daily dots & micro pct badges + quick-jump pills
 */
export function TradingCalendarPicker({ align = "left" }: { align?: "left" | "right" }) {
  const rollingDays = useTerminalStore((s) => s.rollingDays);
  const dayIdx = useTerminalStore((s) => s.dayIdx);
  const setDayIdx = useTerminalStore((s) => s.setDayIdx);

  const [open, setOpen] = useState(false);
  const [hoverIso, setHoverIso] = useState<string | null>(null);
  const boxRef = useRef<HTMLDivElement | null>(null);

  const activeDay = rollingDays[dayIdx] ?? rollingDays[rollingDays.length - 1];
  const latestIdx = Math.max(0, rollingDays.length - 1);
  const isHistorical = rollingDays.length > 0 && dayIdx < latestIdx;

  // Map ISO date -> { index, pulse }
  const dayByIso = useMemo(() => {
    const map = new Map<string, { idx: number; day: RollingDayPulse }>();
    rollingDays.forEach((d, idx) => map.set(d.iso, { idx, day: d }));
    return map;
  }, [rollingDays]);

  // Active calendar viewing month [year, monthIdx 0..11]
  const [viewYear, setViewYear] = useState(2026);
  const [viewMonth, setViewMonth] = useState(10);

  useEffect(() => {
    if (!open) setHoverIso(null);
    if (!activeDay?.iso) return;
    const [y, m] = activeDay.iso.split("-").map(Number);
    if (y && m) {
      setViewYear(y);
      setViewMonth(m - 1);
    }
  }, [activeDay?.iso, open]);

  // Close popover on outside click or ESC
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  // Available month boundaries
  const minMonthKey = rollingDays[0]?.iso ? rollingDays[0].iso.slice(0, 7) : "2026-01";
  const maxMonthKey = rollingDays[latestIdx]?.iso ? rollingDays[latestIdx].iso.slice(0, 7) : "2026-12";
  const curMonthKey = monthKey(viewYear, viewMonth);
  const canPrevMonth = curMonthKey > minMonthKey;
  const canNextMonth = curMonthKey < maxMonthKey;

  const shiftMonth = (delta: number) => {
    const dt = new Date(viewYear, viewMonth + delta, 1);
    setViewYear(dt.getFullYear());
    setViewMonth(dt.getMonth());
  };

  // Build Monday-first calendar cells for viewYear / viewMonth
  const cells = useMemo(() => {
    const first = new Date(viewYear, viewMonth, 1);
    const daysInMonth = new Date(viewYear, viewMonth + 1, 0).getDate();
    const startOffset = (first.getDay() + 6) % 7; // Mon=0 .. Sun=6
    const out: Array<{ iso: string; num: number } | null> = [];
    for (let i = 0; i < startOffset; i++) out.push(null);
    for (let d = 1; d <= daysInMonth; d++) {
      const iso = `${viewYear}-${String(viewMonth + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
      out.push({ iso, num: d });
    }
    return out;
  }, [viewYear, viewMonth]);

  // Compute quick-jump shortcuts from real trading calendar
  const shortcuts = useMemo(() => {
    if (rollingDays.length === 0) return [];
    const list: Array<{ label: string; idx: number }> = [{ label: "最新交易日", idx: latestIdx }];
    if (latestIdx >= 1) list.push({ label: "前一日", idx: latestIdx - 1 });
    if (latestIdx >= 5) list.push({ label: "5日前", idx: latestIdx - 5 });

    // Find most recent Friday strictly before latest day
    for (let i = latestIdx - 1; i >= Math.max(0, latestIdx - 10); i--) {
      const [y, m, d] = rollingDays[i].iso.split("-").map(Number);
      if (new Date(y, m - 1, d).getDay() === 5) {
        list.push({ label: "上周五", idx: i });
        break;
      }
    }
    if (latestIdx >= 20) list.push({ label: "20日前", idx: latestIdx - 20 });
    return list;
  }, [rollingDays, latestIdx]);

  const previewDay = (hoverIso ? dayByIso.get(hoverIso)?.day : null) ?? activeDay;

  if (!activeDay) return null;

  return (
    <div ref={boxRef} className="relative inline-flex items-center">
      {/* Compact Trigger Bar: [ ‹ ] [ Calendar 2026-11-27 周五 +3.73% ▾ ] [ › ] */}
      <div className="inline-flex h-8 items-center overflow-hidden rounded-lg border border-hairline bg-subtle text-xs">
        <button
          type="button"
          disabled={dayIdx <= 0}
          onClick={() => setDayIdx(dayIdx - 1)}
          title="上一交易日"
          className="flex h-full w-7 items-center justify-center border-r border-hairline text-ink2 transition-colors hover:bg-panel hover:text-ink1 disabled:cursor-not-allowed disabled:opacity-35"
        >
          <ChevronLeft className="h-3.5 w-3.5" />
        </button>

        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          className={`flex h-full items-center gap-1.5 whitespace-nowrap px-2.5 transition-colors hover:bg-panel ${
            open ? "bg-panel text-ink1" : "text-ink1"
          }`}
        >
          <CalendarDays className="h-3.5 w-3.5 shrink-0 text-optic" />
          <span className="font-mono-num font-bold">{activeDay.iso}</span>
          <span className="text-[11px] text-ink2">{getWeekdayCn(activeDay.iso)}</span>
          <span
            className={`font-mono-num hidden rounded px-1.5 py-0.5 text-[10px] font-semibold sm:inline ${
              activeDay.shPct >= 0 ? "bg-up/15 text-up" : "bg-down/15 text-down"
            }`}
          >
            {activeDay.shChg}
          </span>
          {isHistorical && (
            <span className="hidden items-center gap-0.5 rounded bg-gold/15 px-1.5 py-0.5 text-[10px] font-semibold text-gold md:inline-flex">
              <History className="h-2.5 w-2.5" />
              历史
            </span>
          )}
          <ChevronDown className={`h-3 w-3 text-ink2 transition-transform ${open ? "rotate-180" : ""}`} />
        </button>

        <button
          type="button"
          disabled={dayIdx >= latestIdx}
          onClick={() => setDayIdx(dayIdx + 1)}
          title="下一交易日"
          className="flex h-full w-7 items-center justify-center border-l border-hairline text-ink2 transition-colors hover:bg-panel hover:text-ink1 disabled:cursor-not-allowed disabled:opacity-35"
        >
          <ChevronRight className="h-3.5 w-3.5" />
        </button>
      </div>

      {/* Institution-Grade Trading Calendar Popover */}
      {open && (
        <div
          className={`absolute top-9 z-50 w-[348px] rounded-xl border border-hairline bg-panel p-3 shadow-2xl ${
            align === "right" ? "right-0" : "left-0"
          }`}
        >
          {/* Quick-Jump Shortcuts */}
          <div className="mb-2.5 flex flex-wrap items-center gap-1 border-b border-hairline pb-2.5">
            {shortcuts.map((sc) => {
              const isCur = sc.idx === dayIdx;
              return (
                <button
                  key={sc.label}
                  type="button"
                  onClick={() => {
                    setDayIdx(sc.idx);
                    setOpen(false);
                  }}
                  className={`rounded-md px-2 py-1 text-[11px] font-medium transition-colors ${
                    isCur
                      ? "bg-optic font-semibold text-slate-950"
                      : "bg-subtle text-ink2 hover:bg-optic/15 hover:text-optic"
                  }`}
                >
                  {sc.label}
                </button>
              );
            })}
          </div>

          {/* Month Header */}
          <div className="mb-2 flex items-center justify-between px-1">
            <button
              type="button"
              disabled={!canPrevMonth}
              onClick={() => shiftMonth(-1)}
              className="flex h-6 w-6 items-center justify-center rounded border border-hairline bg-subtle text-ink2 hover:text-ink1 disabled:opacity-30"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </button>
            <div className="font-mono-num text-xs font-bold text-ink1">
              {viewYear} 年 {String(viewMonth + 1).padStart(2, "0")} 月
              <span className="ml-1.5 font-sans text-[10px] font-normal text-ink2">
                （近 {rollingDays.length} 交易日）
              </span>
            </div>
            <button
              type="button"
              disabled={!canNextMonth}
              onClick={() => shiftMonth(1)}
              className="flex h-6 w-6 items-center justify-center rounded border border-hairline bg-subtle text-ink2 hover:text-ink1 disabled:opacity-30"
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>

          {/* Weekday Headers */}
          <div className="mb-1 grid grid-cols-7 text-center text-[10px] font-medium text-ink2">
            {WEEKDAYS_CN.map((w, idx) => (
              <div key={w} className={`py-1 ${idx >= 5 ? "opacity-50" : ""}`}>
                {w}
              </div>
            ))}
          </div>

          {/* Calendar Days Grid */}
          <div className="grid grid-cols-7 gap-1">
            {cells.map((cell, i) => {
              if (!cell) return <div key={`empty-${i}`} className="h-11" />;
              const hit = dayByIso.get(cell.iso);
              const selected = hit?.idx === dayIdx;
              const isLatest = hit?.idx === latestIdx;

              if (!hit) {
                return (
                  <div
                    key={cell.iso}
                    className="flex h-11 cursor-not-allowed flex-col items-center justify-center rounded-md text-[11px] text-ink2/30"
                    title="休市 / 非交易日"
                  >
                    <span className="font-mono-num">{cell.num}</span>
                  </div>
                );
              }

              const up = hit.day.shPct >= 0;
              return (
                <button
                  key={cell.iso}
                  type="button"
                  onMouseEnter={() => setHoverIso(cell.iso)}
                  onMouseLeave={() => setHoverIso(null)}
                  onClick={() => {
                    setDayIdx(hit.idx);
                    setOpen(false);
                  }}
                  className={`relative flex h-11 flex-col items-center justify-center rounded-md border text-center transition-all ${
                    selected
                      ? "border-optic bg-optic text-slate-950 shadow-sm"
                      : "border-transparent bg-subtle/70 text-ink1 hover:border-optic/60 hover:bg-subtle"
                  }`}
                >
                  {isLatest && (
                    <span
                      className={`absolute right-1 top-0.5 text-[8px] font-bold ${
                        selected ? "text-slate-950" : "text-gold"
                      }`}
                    >
                      新
                    </span>
                  )}
                  <span className="font-mono-num text-[11px] font-bold leading-none">{cell.num}</span>
                  <span
                    className={`font-mono-num mt-1 text-[9px] leading-none ${
                      selected
                        ? "font-semibold text-slate-950/90"
                        : up
                        ? "text-up"
                        : "text-down"
                    }`}
                  >
                    {hit.day.shPct > 0 ? "+" : ""}
                    {hit.day.shPct.toFixed(1)}%
                  </span>
                </button>
              );
            })}
          </div>

          {/* Live Hovered / Selected Day Preview Footer */}
          {previewDay && (
            <div className="mt-2.5 flex items-center justify-between gap-2 rounded-lg border border-hairline bg-subtle px-2.5 py-2 text-[11px]">
              <div className="min-w-0">
                <div className="flex items-center gap-1.5">
                  <span className="font-mono-num font-bold text-ink1">{previewDay.iso}</span>
                  <span className="text-ink2">{getWeekdayCn(previewDay.iso)}</span>
                  <span className="rounded bg-panel px-1.5 py-0.5 text-[10px] font-medium text-gold">
                    {previewDay.regime}
                  </span>
                </div>
                <div className="font-mono-num mt-0.5 flex items-center gap-2 text-[10px] text-ink2">
                  <span>
                    上证{" "}
                    <b className={previewDay.shPct >= 0 ? "text-up" : "text-down"}>
                      {previewDay.shClose.toFixed(0)} ({previewDay.shChg})
                    </b>
                  </span>
                  <span>额 {previewDay.amt}</span>
                  {previewDay.zt > 0 && (
                    <span>
                      涨停 <b className="text-up">{previewDay.zt}</b>家
                    </span>
                  )}
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-1.5 text-[10px] text-ink2">
                <span className="inline-block h-2 w-2 rounded-full bg-up" />涨
                <span className="inline-block h-2 w-2 rounded-full bg-down" />跌
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

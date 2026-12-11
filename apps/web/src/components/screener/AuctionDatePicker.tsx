"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { CalendarDays, ChevronDown, ChevronLeft, ChevronRight, History, RotateCcw } from "lucide-react";
import type { AuctionDateItem } from "@/types/callAuction";

const WEEKDAYS_CN = ["一", "二", "三", "四", "五", "六", "日"];
const WEEKDAY_LABEL = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];

export function getAuctionWeekdayCn(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  if (!y || !m || !d) return "";
  return WEEKDAY_LABEL[new Date(y, m - 1, d).getDay()] || "";
}

function monthKey(year: number, monthIdx: number): string {
  return `${year}-${String(monthIdx + 1).padStart(2, "0")}`;
}

export function emotionBadgeTone(label: string): { pill: string; cellText: string } {
  if (label === "高潮" || label === "发酵") return { pill: "bg-up/15 text-up border-up/35", cellText: "text-up" };
  if (label === "启动") return { pill: "bg-gold/15 text-gold border-gold/35", cellText: "text-gold" };
  if (label === "分歧") return { pill: "bg-optic/15 text-optic border-optic/35", cellText: "text-optic" };
  if (label === "退潮" || label === "冰点") return { pill: "bg-down/15 text-down border-down/35", cellText: "text-down" };
  return { pill: "bg-subtle text-ink2 border-hairline", cellText: "text-ink2" };
}

export interface AuctionDatePickerProps {
  availableDates: AuctionDateItem[];
  selectedDate: string;
  fallbackDate?: string;
  onSelectDate: (nextDate: string) => void;
  align?: "left" | "right";
}

/** Custom Call-Auction Calendar Picker aligned with global TradingCalendarPicker tokens. */
export function AuctionDatePicker({
  availableDates,
  selectedDate,
  fallbackDate,
  onSelectDate,
  align = "left",
}: AuctionDatePickerProps) {
  const [open, setOpen] = useState(false);
  const [hoverIso, setHoverIso] = useState<string | null>(null);
  const boxRef = useRef<HTMLDivElement | null>(null);

  const latestDate = availableDates[0]?.trade_date || fallbackDate || "";
  const activeIso = selectedDate || latestDate;
  const isReplay = Boolean(selectedDate && latestDate && selectedDate !== latestDate);

  const dateMap = useMemo(() => {
    const map = new Map<string, { idx: number; item: AuctionDateItem }>();
    availableDates.forEach((item, idx) => map.set(item.trade_date, { idx, item }));
    return map;
  }, [availableDates]);

  const activeEntry = activeIso ? dateMap.get(activeIso) : undefined;
  const curIdx = activeEntry?.idx ?? 0;
  const activeItem = activeEntry?.item ?? availableDates[0] ?? null;

  // Descending order: older = curIdx + 1, newer = curIdx - 1
  const canPrevDay = availableDates.length > 0 && curIdx < availableDates.length - 1;
  const canNextDay = availableDates.length > 0 && curIdx > 0;

  const pickByIso = (iso: string) => {
    onSelectDate(iso === latestDate ? "" : iso);
    setOpen(false);
  };

  const [viewYear, setViewYear] = useState(2026);
  const [viewMonth, setViewMonth] = useState(11);

  useEffect(() => {
    if (!open) setHoverIso(null);
    if (!activeIso) return;
    const [y, m] = activeIso.split("-").map(Number);
    if (y && m) {
      setViewYear(y);
      setViewMonth(m - 1);
    }
  }, [activeIso, open]);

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

  const maxMonthKey = availableDates[0]?.trade_date?.slice(0, 7) || "2026-12";
  const minMonthKey = availableDates[availableDates.length - 1]?.trade_date?.slice(0, 7) || maxMonthKey;
  const curMonthKey = monthKey(viewYear, viewMonth);

  const shiftMonth = (delta: number) => {
    const dt = new Date(viewYear, viewMonth + delta, 1);
    setViewYear(dt.getFullYear());
    setViewMonth(dt.getMonth());
  };

  const cells = useMemo(() => {
    const first = new Date(viewYear, viewMonth, 1);
    const daysInMonth = new Date(viewYear, viewMonth + 1, 0).getDate();
    const startOffset = (first.getDay() + 6) % 7;
    const out: Array<{ iso: string; num: number } | null> = Array.from({ length: startOffset }, () => null);
    for (let d = 1; d <= daysInMonth; d++) {
      out.push({ iso: `${viewYear}-${String(viewMonth + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`, num: d });
    }
    return out;
  }, [viewYear, viewMonth]);

  const shortcuts = useMemo(() => {
    if (availableDates.length === 0) return [];
    const list: Array<{ label: string; iso: string }> = [{ label: "最新竞价日", iso: availableDates[0].trade_date }];
    if (availableDates.length > 1) list.push({ label: "前一日", iso: availableDates[1].trade_date });
    if (availableDates.length > 5) list.push({ label: "5日前", iso: availableDates[5].trade_date });
    for (let i = 1; i < Math.min(availableDates.length, 10); i++) {
      const [y, m, d] = availableDates[i].trade_date.split("-").map(Number);
      if (new Date(y, m - 1, d).getDay() === 5) {
        list.push({ label: "上周五", iso: availableDates[i].trade_date });
        break;
      }
    }
    if (availableDates.length > 20) list.push({ label: "20日前", iso: availableDates[20].trade_date });
    return list;
  }, [availableDates]);

  const previewItem = (hoverIso ? dateMap.get(hoverIso)?.item : null) ?? activeItem;
  const triggerTone = emotionBadgeTone(activeItem?.emotion_label || "");

  return (
    <div ref={boxRef} className="relative inline-flex items-center">
      <div aria-label="历史竞价日期回放" className="inline-flex h-7 items-center overflow-hidden rounded-lg border border-hairline bg-subtle text-[11px]">
        <button
          type="button"
          disabled={!canPrevDay}
          onClick={() => canPrevDay && pickByIso(availableDates[curIdx + 1].trade_date)}
          title="上一竞价交易日"
          className="flex h-full w-6 items-center justify-center border-r border-hairline text-ink2 transition-colors hover:bg-panel hover:text-ink1 disabled:cursor-not-allowed disabled:opacity-35"
        >
          <ChevronLeft className="h-3.5 w-3.5" />
        </button>

        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          className={`flex h-full items-center gap-1.5 whitespace-nowrap px-2.5 transition-colors hover:bg-panel ${open ? "bg-panel text-ink1" : "text-ink1"}`}
        >
          <CalendarDays className="h-3.5 w-3.5 shrink-0 text-optic" />
          <span className="font-mono-num font-bold">{activeIso || "最新交易日"}</span>
          {activeIso && <span className="text-[10.5px] text-ink2">{getAuctionWeekdayCn(activeIso)}</span>}
          {activeItem?.emotion_label && (
            <span className={`hidden rounded border px-1.5 py-0.5 text-[9.5px] font-semibold leading-none sm:inline ${triggerTone.pill}`}>
              {activeItem.emotion_label}
            </span>
          )}
          {isReplay && (
            <span className="inline-flex items-center gap-0.5 rounded bg-purpleWarn/15 px-1.5 py-0.5 text-[9.5px] font-semibold leading-none text-purpleWarn">
              <History className="h-2.5 w-2.5" />
              回放
            </span>
          )}
          <ChevronDown className={`h-3 w-3 text-ink2 transition-transform ${open ? "rotate-180" : ""}`} />
        </button>

        <button
          type="button"
          disabled={!canNextDay}
          onClick={() => canNextDay && pickByIso(availableDates[curIdx - 1].trade_date)}
          title="下一竞价交易日"
          className="flex h-full w-6 items-center justify-center border-l border-hairline text-ink2 transition-colors hover:bg-panel hover:text-ink1 disabled:cursor-not-allowed disabled:opacity-35"
        >
          <ChevronRight className="h-3.5 w-3.5" />
        </button>
      </div>

      {open && (
        <div className={`pgc-pop-in absolute top-8 z-50 w-[356px] rounded-xl border border-hairline bg-panel p-3 shadow-2xl ${align === "right" ? "right-0" : "left-0"}`}>
          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-1 border-b border-hairline pb-2">
            <div className="flex flex-wrap items-center gap-1">
              {shortcuts.map((sc) => (
                <button
                  key={sc.label}
                  type="button"
                  onClick={() => pickByIso(sc.iso)}
                  className={`rounded-md px-2 py-1 text-[10.5px] font-medium transition-colors ${
                    sc.iso === activeIso ? "bg-optic font-semibold text-slate-950" : "bg-subtle text-ink2 hover:bg-optic/15 hover:text-optic"
                  }`}
                >
                  {sc.label}
                </button>
              ))}
            </div>
            {isReplay && (
              <button
                type="button"
                onClick={() => {
                  onSelectDate("");
                  setOpen(false);
                }}
                className="inline-flex items-center gap-1 rounded-md border border-optic/45 bg-optic/15 px-2 py-1 text-[10.5px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
              >
                <RotateCcw className="h-3 w-3" />
                回最新
              </button>
            )}
          </div>

          <div className="mb-2 flex items-center justify-between px-1">
            <button
              type="button"
              disabled={curMonthKey <= minMonthKey}
              onClick={() => shiftMonth(-1)}
              className="flex h-6 w-6 items-center justify-center rounded border border-hairline bg-subtle text-ink2 hover:text-ink1 disabled:opacity-30"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </button>
            <div className="font-mono-num text-xs font-bold text-ink1">
              {viewYear} 年 {String(viewMonth + 1).padStart(2, "0")} 月
              <span className="ml-1.5 font-sans text-[10px] font-normal text-ink2">（近 {availableDates.length} 竞价日）</span>
            </div>
            <button
              type="button"
              disabled={curMonthKey >= maxMonthKey}
              onClick={() => shiftMonth(1)}
              className="flex h-6 w-6 items-center justify-center rounded border border-hairline bg-subtle text-ink2 hover:text-ink1 disabled:opacity-30"
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>

          <div className="mb-1 grid grid-cols-7 text-center text-[10px] font-medium text-ink2">
            {WEEKDAYS_CN.map((w, idx) => (
              <div key={w} className={`py-1 ${idx >= 5 ? "opacity-45" : ""}`}>{w}</div>
            ))}
          </div>

          <div className="grid grid-cols-7 gap-1">
            {cells.map((cell, i) => {
              if (!cell) return <div key={`empty-${i}`} className="h-11" />;
              const hit = dateMap.get(cell.iso);
              if (!hit) {
                return (
                  <div key={cell.iso} className="flex h-11 cursor-not-allowed items-center justify-center rounded-md text-[11px] text-ink2/30" title="非交易日 / 暂无竞价归档">
                    <span className="font-mono-num">{cell.num}</span>
                  </div>
                );
              }
              const selected = cell.iso === activeIso;
              const isLatest = cell.iso === latestDate;
              const emo = hit.item.emotion_label || "";
              const tone = emotionBadgeTone(emo);
              return (
                <button
                  key={cell.iso}
                  type="button"
                  onMouseEnter={() => setHoverIso(cell.iso)}
                  onMouseLeave={() => setHoverIso(null)}
                  onClick={() => pickByIso(cell.iso)}
                  className={`relative flex h-11 flex-col items-center justify-center rounded-md border text-center transition-all ${
                    selected ? "border-optic bg-optic text-slate-950 shadow-sm" : "border-transparent bg-subtle/70 text-ink1 hover:border-optic/60 hover:bg-subtle"
                  }`}
                >
                  {isLatest && (
                    <span className={`absolute right-1 top-0.5 text-[8px] font-bold ${selected ? "text-slate-950" : "text-gold"}`}>新</span>
                  )}
                  <span className="font-mono-num text-[11px] font-bold leading-none">{cell.num}</span>
                  <span className={`mt-1 text-[9px] leading-none ${selected ? "font-semibold text-slate-950/90" : tone.cellText}`}>
                    {emo || (hit.item.is_frozen ? "定格" : "盘中")}
                  </span>
                </button>
              );
            })}
          </div>

          {previewItem && (
            <div className="mt-2.5 flex items-center justify-between gap-2 rounded-lg border border-hairline bg-subtle px-2.5 py-2 text-[11px]">
              <div className="min-w-0 space-y-0.5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono-num font-bold text-ink1">{previewItem.trade_date}</span>
                  <span className="text-[10px] text-ink2">{getAuctionWeekdayCn(previewItem.trade_date)}</span>
                  {previewItem.emotion_label && (
                    <span className={`rounded border px-1.5 py-0.5 text-[9.5px] font-semibold leading-none ${emotionBadgeTone(previewItem.emotion_label).pill}`}>
                      {previewItem.emotion_label}
                    </span>
                  )}
                  <span className="rounded bg-panel px-1.5 py-0.5 text-[9.5px] text-ink2">
                    {previewItem.is_frozen ? "09:25 已定格" : "盘中实时"}
                  </span>
                </div>
                <div className="flex flex-wrap items-center gap-2 text-[10px] text-ink2">
                  <span className="truncate">领涨主线 <b className="text-ink1">{previewItem.top_sector_name || "暂无主线记录"}</b></span>
                  <span className="font-mono-num shrink-0">竞价 <b className="text-ink1">{previewItem.stock_count}</b> 只</span>
                </div>
              </div>
              <div className="flex shrink-0 flex-col items-end gap-0.5 text-[9.5px] text-ink2">
                <span className="flex items-center gap-1"><i className="inline-block h-1.5 w-1.5 rounded-full bg-up" />高潮/发酵</span>
                <span className="flex items-center gap-1"><i className="inline-block h-1.5 w-1.5 rounded-full bg-down" />冰点/退潮</span>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

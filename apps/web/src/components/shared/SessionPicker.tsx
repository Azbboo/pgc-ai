"use client";

import { composing } from "@/lib/composition";
import * as Dialog from "@radix-ui/react-dialog";
import { CalendarDays, ChevronDown, ChevronLeft, ChevronRight, X } from "lucide-react";
import { type KeyboardEvent, type ReactNode, useLayoutEffect, useRef, useState } from "react";
import { calendarState } from "@/lib/domesticSession";
import { calendarPosition, cellsForMonth, closest, monthMove, moveSession, weekday } from "./sessionDates";

type Props = {
  label: string;
  triggerTitle: string;
  triggerLabel?: string;
  align: "left" | "right";
  value: string;
  latest?: string;
  days: string[];
  previous?: string;
  next?: string;
  variant?: "auction";
  select: (date: string) => void;
  badge: ReactNode;
  hint: string;
  shortcuts: { date: string; label: string; active: boolean }[];
  cell: (date: string) => { label: string; value?: string; tone?: string; title?: string; empty?: boolean };
  preview: (date: string) => ReactNode;
};

const stepButton =
  "inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-subtle text-ink2 transition-colors hover:bg-panel hover:text-ink1 disabled:cursor-not-allowed disabled:opacity-35";
const keys = ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"];

function useCalendarPlacement(right: boolean) {
  const anchor = useRef<HTMLButtonElement>(null);
  const [dialog, setDialog] = useState<HTMLDivElement | null>(null);
  useLayoutEffect(() => {
    const button = anchor.current;
    if (!dialog || !button) return;
    const viewport = window.visualViewport;
    const place = () => {
      const bounds = {
        width: viewport?.width ?? window.innerWidth,
        height: viewport?.height ?? window.innerHeight,
        left: viewport?.offsetLeft ?? 0,
        top: viewport?.offsetTop ?? 0,
      };
      dialog.style.maxHeight = Math.max(1, bounds.height - 16) + "px";
      dialog.style.width = Math.max(1, Math.min(362, bounds.width - 16)) + "px";
      const pos = calendarPosition(
        button.getBoundingClientRect(),
        dialog.offsetWidth,
        dialog.offsetHeight,
        bounds,
        right
      );
      dialog.style.left = pos.left + "px";
      dialog.style.top = pos.top + "px";
    };
    place();
    const observer = new ResizeObserver(place);
    observer.observe(dialog);
    observer.observe(button);
    window.addEventListener("resize", place);
    viewport?.addEventListener("scroll", place);
    viewport?.addEventListener("resize", place);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", place);
      viewport?.removeEventListener("scroll", place);
      viewport?.removeEventListener("resize", place);
    };
  }, [dialog, right]);
  return { anchor, bind: setDialog };
}

export function SessionPicker(props: Props) {
  const { days, value, variant, previous, next } = props;
  const [open, setOpen] = useState(false);
  const [iso, setIso] = useState("");
  const [hover, setHover] = useState<string | null>(null);
  const [focus, setFocus] = useState(false);
  const { anchor, bind } = useCalendarPlacement(props.align === "right");
  const button = useRef<HTMLButtonElement>(null);
  const pivot = days.includes(iso) ? iso : closest(days, value);
  const eligible = new Set(days);
  const calendar = open && pivot ? cellsForMonth(pivot) : null;
  const prevMonth = calendar ? monthMove(days, pivot, -1) : undefined;
  const nextMonth = calendar ? monthMove(days, pivot, 1) : undefined;
  const stepLabel = variant ? "竞价交易日" : "交易日";

  useLayoutEffect(() => {
    if (open && focus && button.current) {
      button.current.focus({ preventScroll: true });
      button.current.scrollIntoView({ block: "nearest" });
      setFocus(false);
    }
  }, [open, focus, pivot]);

  const handleOpenChange = (visible: boolean) => {
    setHover(null);
    setFocus(false);
    if (visible) setIso(value);
    setOpen(visible);
  };
  const select = (day: string) => {
    handleOpenChange(false);
    props.select(day);
  };
  function step(day?: string) {
    if (!day) return;
    setHover(null);
    setIso(day);
    setFocus(true);
  }
  function keyboard(e: KeyboardEvent<HTMLButtonElement>, day: string) {
    if (e.altKey || composing(e.nativeEvent) || !keys.includes(e.key)) return;
    e.preventDefault();
    e.stopPropagation();
    step(moveSession(days, day, e.key, e.ctrlKey || e.metaKey));
  }

  return (
    <Dialog.Root open={open} onOpenChange={handleOpenChange}>
      <div
        aria-label={variant ? "历史竞价日期回放" : "交易日期"}
        className="pgc-session-picker inline-flex h-8 max-w-full items-center rounded-subtle bg-subtle text-xs"
      >
        <button
          type="button"
          disabled={!previous}
          title={"上一" + stepLabel}
          onClick={() => previous && select(previous)}
          className={stepButton}
        >
          <ChevronLeft size={14} />
        </button>
        <Dialog.Trigger
          ref={anchor}
          type="button"
          title={props.triggerTitle}
          aria-label={props.triggerLabel}
          className="flex h-full min-w-0 items-center gap-1.5 whitespace-nowrap rounded-subtle px-2 text-ink1 transition-colors hover:bg-panel data-[state=open]:bg-panel max-sm:px-1"
        >
          <CalendarDays className="shrink-0 text-optic" size={14} />
          <span className="font-mono-num font-semibold">{value}</span>
          <span className="text-[11px] text-ink2">{weekday(value)}</span>
          {props.badge}
          <ChevronDown
            className={"shrink-0 text-ink2 transition-transform " + (open ? "rotate-180" : "")}
            size={12}
          />
        </Dialog.Trigger>
        <button
          type="button"
          disabled={!next}
          title={"下一" + stepLabel}
          onClick={() => next && select(next)}
          className={stepButton}
        >
          <ChevronRight size={14} />
        </button>
      </div>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[120] bg-black/30" />
        <Dialog.Content
          ref={bind}
          className="desk-scroll fixed z-[121] max-h-[calc(100dvh-16px)] w-[min(362px,calc(100vw-16px))] overflow-y-auto overscroll-contain rounded-card bg-panel p-3 text-xs text-ink1 shadow-2xl"
          onOpenAutoFocus={(e) => {
            if (button.current) {
              e.preventDefault();
              button.current.focus({ preventScroll: true });
              button.current.scrollIntoView({ block: "nearest" });
            }
          }}
        >
          <Dialog.Title className="sr-only">{props.label}</Dialog.Title>
          <Dialog.Description className="sr-only">
            左右逐日移动，上下按周移动，翻页键切换月份。按回车选择，退出键关闭。
          </Dialog.Description>
          <div className="mb-2 flex items-start gap-1">
            <div className="flex flex-1 flex-wrap gap-1">
              {props.shortcuts.map((sc) => (
                <button
                  type="button"
                  key={sc.label}
                  aria-pressed={sc.active}
                  onClick={() => select(sc.date)}
                  className="min-h-7 rounded-subtle bg-subtle px-2 text-[11px] text-ink2 hover:text-optic aria-pressed:bg-optic/15 aria-pressed:text-optic max-sm:min-h-8"
                >
                  {sc.label}
                </button>
              ))}
            </div>
            <Dialog.Close aria-label="关闭日历" className={stepButton}>
              <X size={16} />
            </Dialog.Close>
          </div>
          {calendar && (
            <>
              <div className="mb-1 flex items-center justify-between">
                <button
                  type="button"
                  aria-label="上个月"
                  disabled={!prevMonth}
                  onClick={() => step(prevMonth)}
                  className={stepButton}
                >
                  <ChevronLeft size={15} />
                </button>
                <div className="font-mono-num text-xs font-semibold" aria-live="polite">
                  {pivot.slice(0, 4)} 年 {pivot.slice(5, 7)} 月
                  <span className="ml-2 font-sans text-[10px] font-normal text-ink2">{props.hint}</span>
                </div>
                <button
                  type="button"
                  aria-label="下个月"
                  disabled={!nextMonth}
                  onClick={() => step(nextMonth)}
                  className={stepButton}
                >
                  <ChevronRight size={15} />
                </button>
              </div>
              <div className="mb-1 grid grid-cols-7 text-center text-[11px] text-ink2" aria-hidden>
                {Array.from("一二三四五六日", (w) => (
                  <span className="py-1" key={w}>
                    {w}
                  </span>
                ))}
              </div>
              <div className="grid grid-cols-7 gap-1" onMouseLeave={() => setHover(null)}>
                {calendar.dates.map((day, i) => {
                  const style = i === 0 ? { gridColumnStart: calendar.column } : undefined;
                  if (!eligible.has(day)) {
                    const state = calendarState(day);
                    return (
                      <div
                        key={day}
                        style={style}
                        className="font-mono-num flex h-11 cursor-not-allowed items-center justify-center text-[11px] text-ink2/50"
                        onMouseEnter={() => setHover(null)}
                        title={state === "trading" ? "无可用记录" : state === "unknown" ? "日历待核" : "休市"}
                      >
                        {i + 1}
                      </div>
                    );
                  }
                  const selected = day === value;
                  const cell = props.cell(day);
                  return (
                    <button
                      type="button"
                      key={day}
                      style={style}
                      data-iso={day}
                      aria-current={selected ? "date" : undefined}
                      aria-label={day + " " + cell.label}
                      title={cell.title}
                      ref={day === pivot ? button : undefined}
                      tabIndex={day === pivot ? 0 : -1}
                      onFocus={() => {
                        if (day !== pivot) setIso(day);
                      }}
                      onMouseEnter={() => setHover(day)}
                      onKeyDown={(event) => keyboard(event, day)}
                      onClick={() => select(day)}
                      className={
                        "relative flex h-11 min-w-0 flex-col items-center justify-center rounded-subtle transition-colors focus-visible:z-10 focus-visible:outline focus-visible:outline-2 focus-visible:outline-optic " +
                        (selected
                          ? "bg-optic text-[var(--control-ink)]"
                          : cell.empty
                            ? "text-ink2 hover:bg-subtle"
                            : "bg-subtle/70 hover:bg-optic/15")
                      }
                    >
                      {props.latest === day && (
                        <span
                          className={
                            "absolute right-1 top-1 h-1 w-1 rounded-full " +
                            (selected ? "bg-current" : "bg-gold")
                          }
                          aria-label="最新记录"
                        />
                      )}
                      <span className="font-mono-num text-[11px] font-semibold leading-none">{i + 1}</span>
                      {cell.value && (
                        <span
                          className={
                            "mt-1 max-w-full leading-none " +
                            (variant ? "text-[10px] " : "font-mono-num text-[11px] ") +
                            (selected ? "font-semibold" : (cell.tone ?? "text-ink2"))
                          }
                        >
                          {cell.value}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
              {props.preview(hover && eligible.has(hover) ? hover : pivot)}
            </>
          )}
          {!calendar && <p className="p-3 text-ink2">暂无可用交易日</p>}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

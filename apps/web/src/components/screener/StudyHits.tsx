"use client";

import { useLayoutEffect, useRef, useState } from "react";
import type { StudyDay } from "./studyModel";
import css from "./Study.module.css";

type Props = { days: StudyDay[]; missing?: string[]; current: number; select: (idx: number) => void };

export function StudyHits({ days, missing = [], current, select }: Props) {
  const strip = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<string>();
  const byDate = new Map(days.map((item, i) => [item.day, { ...item, i }]));
  const dates = [...byDate.keys(), ...missing].sort();
  const max = Math.max(...days.map((d) => d.matched));
  const focus = days[current];
  const day = hover ?? focus.day;
  const viewed = byDate.get(day);
  useLayoutEffect(() => {
    const el = strip.current;
    const bar = el?.querySelector<HTMLButtonElement>('[aria-pressed="true"]');
    if (!el || !bar?.parentElement) return;
    el.scrollLeft = bar.parentElement.offsetLeft + (bar.offsetWidth - el.clientWidth) / 2;
  }, [current, days]);
  const move = (key: string) => {
    const idx =
      key === "ArrowLeft"
        ? current + 1
        : key === "ArrowRight"
          ? current - 1
          : key === "Home"
            ? days.length - 1
            : key === "End"
              ? 0
              : -1;
    if (!days[idx]) return false;
    setHover(undefined);
    select(idx);
    strip.current
      ?.querySelector<HTMLButtonElement>('[data-position="' + idx + '"]')
      ?.focus({ preventScroll: true });
    return true;
  };
  return (
    <>
      <div className="font-mono-num tabular-nums my-1.5 flex flex-wrap justify-between gap-1 text-[11px]">
        <span className="text-ink1">
          {day.slice(5)} ·{" "}
          {viewed ? (viewed.covered ? "命中 " + viewed.matched + " 只" : "指标不足") : "缺少行情"}
        </span>
        <span>
          最高 {max} 只 {missing.length > 0 && <span className="ml-1 text-gold">斜纹为行情缺口</span>}
        </span>
      </div>
      <div
        className={css.chart}
        ref={strip}
        role="group"
        aria-label="逐日命中数，可按左右键切换"
        onMouseLeave={() => setHover(undefined)}
        onKeyDown={(e) => {
          if (move(e.key)) e.preventDefault();
        }}
      >
        {dates.map((date, i) => {
          const d = byDate.get(date);
          const label = date + (!d ? " 缺少行情" : d.covered ? " 命中 " + d.matched + " 只" : " 指标不足");
          const active = d?.i === current;
          const showDate = dates.length <= 6 || (dates.length - i - 1) % 4 === 0;
          return (
            <div className={css.column} key={date} onMouseEnter={() => setHover(date)}>
              {d ? (
                <button
                  type="button"
                  onClick={() => {
                    setHover(undefined);
                    select(d.i);
                  }}
                  tabIndex={active ? 0 : -1}
                  data-position={d.i}
                  aria-label={label}
                  aria-pressed={active}
                >
                  <span style={{ height: (max ? (100 * d.matched) / max : 0) + "%" }} />
                </button>
              ) : (
                <span className={css.gap} role="img" aria-label={label} />
              )}
              {showDate && <span className={"font-mono-num tabular-nums " + css.tick}>{date.slice(5)}</span>}
            </div>
          );
        })}
      </div>
    </>
  );
}

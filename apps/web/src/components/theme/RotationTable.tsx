"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowUpRight } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { MainlinesComparePayload } from "@/lib/sectorResonanceApi";
import { tone } from "./themeDiscovery";
import { rotationShifts } from "./rotationShifts";

type Props = {
  data: MainlinesComparePayload;
  matrix: boolean;
  openDay: (day: string, code: string) => void;
};

const measures = { change: "当日涨跌", breadth: "红盘占比", share: "成交占比", rank: "共振排名" } as const;
type Measure = keyof typeof measures;

export function RotationTable({ data, matrix, openDay }: Props) {
  const [measure, setMeasure] = useState<Measure>("change");
  const pane = useRef<HTMLDivElement>(null);
  const shifts = useMemo(() => rotationShifts(data), [data]);
  useEffect(() => {
    const el = pane.current;
    if (el && matrix) el.scrollLeft = el.scrollWidth;
  }, [data.dates, matrix]);

  if (!matrix)
    return (
      <div className="space-y-2">
        <p className="text-[11px] leading-5 text-ink2">
          按相邻两日成交占比的变化，列出对比组里增减最明显的方向。无法据此确认同一笔资金的去向。
        </p>
        <div className="max-h-52 space-y-1 overflow-auto">
          {!shifts.length && (
            <p className="p-3 text-xs text-ink2">区间内没有可同时核对的占比上升和下降样本。</p>
          )}
          {shifts.map((row) => (
            <div
              key={row.day}
              className="grid grid-cols-[42px_1fr_1fr] items-center gap-1 rounded-subtle bg-subtle/60 p-1 text-[11px] sm:grid-cols-[88px_1fr_1fr]"
            >
              <span className="font-mono-num text-center text-ink2">{row.day.slice(5)}</span>
              {[row.gained, row.lost].map((m) => (
                <button
                  key={m.code}
                  type="button"
                  className="flex flex-wrap items-center justify-between gap-1 rounded-subtle px-2 py-1 text-left hover:bg-panel"
                  onClick={() => openDay(row.day, m.code)}
                >
                  <b className="inline-flex items-center gap-1">
                    {m.name}
                    <ArrowUpRight className="hidden sm:block" size={12} />
                  </b>
                  <span className={"font-mono-num " + tone(m.diff)}>
                    {m.diff > 0 ? "+" : ""}
                    {m.diff.toFixed(2)} 点
                  </span>
                  <span className="hidden text-ink2 lg:inline">
                    {m.phase} · 红盘 {m.breadth.toFixed(0)}%
                  </span>
                </button>
              ))}
            </div>
          ))}
        </div>
      </div>
    );

  return (
    <section className="space-y-1.5">
      <div className="flex flex-wrap items-center gap-3 text-[11px]">
        {(Object.keys(measures) as Measure[]).map((key) => (
          <button
            key={key}
            type="button"
            aria-pressed={measure === key}
            onClick={() => setMeasure(key)}
            className="h-6 text-ink2 aria-pressed:font-bold aria-pressed:text-optic"
          >
            {measures[key]}
          </button>
        ))}
        <span className="ml-auto text-ink2">点选数值回到当天</span>
      </div>
      <div ref={pane} className="max-h-60 overflow-auto">
        <table className="w-full border-separate border-spacing-0.5 whitespace-nowrap text-[11px]">
          <thead>
            <tr>
              <th className="sticky left-0 top-0 z-20 bg-panel px-2 text-left font-medium text-ink2">
                交易日
              </th>
              {data.dates.map((day) => (
                <th
                  key={day}
                  className="font-mono-num sticky top-0 z-10 min-w-14 bg-panel py-1 font-normal text-ink2"
                >
                  {day.slice(5)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.mainlines.map((m) => (
              <tr key={m.sector_code}>
                <th className="sticky left-0 z-10 max-w-28 truncate bg-panel px-2 text-left font-medium">
                  {m.sector_name}
                </th>
                {data.dates.map((day, index) => {
                  const observation = m.observations[index];
                  if (!observation)
                    return (
                      <td key={day} className="text-center text-ink2">
                        —
                      </td>
                    );
                  const n = observation[measure];
                  const display =
                    measure === "change"
                      ? fmtPct(n)
                      : measure === "rank"
                        ? String(n)
                        : n.toFixed(measure === "share" ? 2 : 1) + "%";
                  const heat =
                    measure === "change"
                      ? n / 4
                      : measure === "breadth"
                        ? (n - 50) / 50
                        : measure === "share"
                          ? n / 10
                          : 1 / Math.max(n, 1);
                  const tint =
                    measure === "share" || measure === "rank"
                      ? "var(--optic)"
                      : heat > 0
                        ? "var(--up)"
                        : "var(--down)";
                  const desc =
                    m.sector_name +
                    " " +
                    day +
                    " " +
                    measures[measure] +
                    " " +
                    display +
                    " · " +
                    observation.phase;
                  return (
                    <td key={day}>
                      <button
                        type="button"
                        aria-label={desc}
                        title={desc}
                        onClick={() => openDay(day, m.sector_code)}
                        className="font-mono-num block h-7 w-full rounded-subtle px-1 text-center hover:ring-1 hover:ring-inset hover:ring-optic"
                        style={{
                          background: `color-mix(in srgb, ${tint} ${Math.round(9 + Math.min(1, Math.abs(heat)) * 40)}%, transparent)`,
                        }}
                      >
                        {display}
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

"use client";

import { ArrowUpRight, ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import type { SectorIntradayPoint } from "@/lib/sectorResonanceApi";
import { fmtPct } from "@/lib/formatters";
import { tone } from "./themeDiscovery";
import { minuteShifts, type MinuteRow } from "./minuteModel";

type Props = {
  rows: MinuteRow[];
  stamps: string[];
  cursor: string;
  onMove: (time: string) => void;
  open: (time: string, code: string) => void;
};

export function MinuteStrip({
  stamps,
  cursor,
  onMove,
  peers = false,
}: Pick<Props, "stamps" | "cursor" | "onMove"> & { peers?: boolean }) {
  const index = stamps.indexOf(cursor);
  if (index < 0) return null;
  const style =
    "grid size-8 shrink-0 place-items-center rounded-subtle text-ink2 hover:bg-subtle disabled:opacity-35";
  return (
    <div
      className="flex min-w-0 flex-1 items-center gap-1"
      role="group"
      aria-label={peers ? "个股走势定位" : "分时定位"}
    >
      <button
        type="button"
        aria-label="上一个时点"
        disabled={!index}
        onClick={() => onMove(stamps[index - 1])}
        className={style}
      >
        <ChevronLeft size={15} />
      </button>
      <time className="font-mono-num text-xs font-semibold text-optic">{cursor}</time>
      <input
        type="range"
        min={0}
        max={stamps.length - 1}
        step={1}
        value={index}
        aria-label={peers ? "选择个股对比时点" : "选择分时时点"}
        aria-valuetext={cursor}
        disabled={stamps.length < 2}
        onChange={(e) => onMove(stamps[e.target.valueAsNumber])}
        className="mx-1 h-7 min-w-12 flex-1 cursor-pointer accent-optic"
      />
      <button
        type="button"
        aria-label="下一个时点"
        disabled={index === stamps.length - 1}
        onClick={() => onMove(stamps[index + 1])}
        className={style}
      >
        <ChevronRight size={15} />
      </button>
    </div>
  );
}

export function minuteLabel(point?: SectorIntradayPoint) {
  return !point
    ? "无记录"
    : point.pct_chg == null
      ? point.observed + "/" + point.total + " 只"
      : fmtPct(point.pct_chg);
}

export function MinuteMatrix({ rows, stamps, cursor, onMove, open }: Props) {
  const panel = useRef<HTMLDivElement>(null);
  const [breadth, setBreadth] = useState(false);
  useEffect(() => {
    const root = panel.current;
    const selected = root?.querySelector<HTMLTableCellElement>("th[data-current=true]");
    if (!root || !selected) return;
    root.scrollLeft = selected.offsetLeft - (root.clientWidth + 40) / 2;
  }, [cursor]);
  return (
    <>
      <div className="mb-2 flex flex-wrap items-center gap-x-3 text-[11px] text-ink2">
        {["分时涨跌", "红盘占比"].map((label, i) => (
          <button
            type="button"
            key={label}
            aria-pressed={breadth === !!i}
            onClick={() => setBreadth(!!i)}
            className="min-h-7 aria-pressed:font-semibold aria-pressed:text-optic"
          >
            {label}
          </button>
        ))}
        <span className="ml-auto">点时间定位 · 点数值看板块</span>
      </div>
      <div
        className="relative max-h-60 snap-x snap-proximity overflow-auto [container-type:inline-size]"
        ref={panel}
      >
        <table
          className="w-full border-separate border-spacing-0.5 whitespace-nowrap text-[11px]"
          aria-label="板块分时强弱矩阵"
        >
          <thead>
            <tr>
              <th className="sticky left-0 top-0 z-20 bg-panel px-2 text-left font-medium text-ink2">时点</th>
              {stamps.map((time) => (
                <th
                  key={time}
                  data-current={cursor === time}
                  className="sticky top-0 z-10 min-w-[max(4rem,calc((100cqw_-_5rem)_/_3))] snap-end bg-panel sm:min-w-16 font-normal text-ink2 data-[current=true]:text-optic"
                >
                  <button
                    type="button"
                    className="font-mono-num h-7 w-full"
                    onClick={() => onMove(time)}
                    aria-pressed={cursor === time}
                  >
                    {time}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.code}>
                <th
                  className="sticky left-0 z-10 w-[70px] min-w-[70px] max-w-[70px] truncate sm:w-auto sm:max-w-28 bg-panel px-2 text-left font-medium"
                  scope="row"
                >
                  {row.name}
                </th>
                {stamps.map((time) => {
                  const point = row.points.get(time);
                  const value = breadth ? point?.breadth : point?.pct_chg;
                  if (value == null)
                    return (
                      <td
                        className="font-mono-num text-center text-ink2"
                        key={time}
                        title={row.name + " " + time + " 分时资料不齐"}
                      >
                        {point ? minuteLabel(point) : "—"}
                      </td>
                    );
                  const heat = breadth ? (value - 50) / 50 : value / 4;
                  const tint = !heat ? "var(--ink-2)" : heat > 0 ? "var(--up)" : "var(--down)";
                  const display = breadth ? value.toFixed(1) + "%" : fmtPct(value);
                  const desc = row.name + " " + time + (breadth ? " 红盘占比 " : " 分时涨跌 ") + display;
                  return (
                    <td key={time}>
                      <button
                        type="button"
                        title={desc}
                        aria-label={desc}
                        onClick={() => open(time, row.code)}
                        className="font-mono-num h-8 w-full rounded-subtle px-1 hover:ring-1 hover:ring-inset hover:ring-optic"
                        style={{
                          background:
                            "color-mix(in srgb, " +
                            tint +
                            " " +
                            Math.round(8 + Math.min(1, Math.abs(heat)) * 40) +
                            "%, transparent)",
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
    </>
  );
}

export function MinuteShifts({ rows, stamps, open, onMove }: Props) {
  const shifts = useMemo(() => minuteShifts(stamps, rows), [stamps, rows]);
  return (
    <div className="space-y-2">
      <p className="text-[11px] leading-5 text-ink2">
        相邻一分钟内，涨幅变化最明显的两个相反方向。价格变化无法证明资金从一方流向另一方。
      </p>
      <div className="max-h-52 space-y-1 overflow-auto">
        {!shifts.length && <p className="p-3 text-xs text-ink2">暂无同一分钟内方向相反的完整记录。</p>}
        {shifts.map(({ time, gained, lost }) => (
          <div
            key={time}
            className="grid grid-cols-[46px_1fr_1fr] items-center gap-1 rounded-subtle bg-subtle/60 p-1 text-[11px] sm:grid-cols-[76px_1fr_1fr]"
          >
            <button className="font-mono-num min-h-8 text-optic" onClick={() => onMove(time)} type="button">
              {time}
            </button>
            {[gained, lost].map((m) => (
              <button
                key={m.code}
                type="button"
                className="flex flex-wrap items-center justify-between gap-1 rounded-subtle px-2 py-1 text-left hover:bg-panel"
                onClick={() => open(time, m.code)}
              >
                <b className="inline-flex items-center gap-1">
                  {m.name}
                  <ArrowUpRight className="hidden sm:block" size={12} />
                </b>
                <span className={"font-mono-num " + tone(m.diff)}>
                  {m.diff > 0 ? "+" : ""}
                  {m.diff.toFixed(2)} 点
                </span>
              </button>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

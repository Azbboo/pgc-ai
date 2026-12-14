"use client";

import { useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { ChartBar } from "lucide-react";
import { scaleBand, scaleLinear } from "d3";
import type { ApiUsGexStrikeItem, ApiUsGexStructureResponse } from "@pgc-ai/api-contract";
import { getThemeColors } from "@/lib/themeColors";
import { fmtGex } from "@/lib/usOptionsHelpers";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { OptionTermTooltip } from "./OptionTermTooltip";
import { profileRows, type StrikeLocation } from "./strikeLocation";

type Props = StrikeLocation & { structure: ApiUsGexStructureResponse };
const grade = (n?: number | null) => (Number.isFinite(n) ? fmtGex(n) : "—");
const summary = (r: ApiUsGexStrikeItem) =>
  "行权价 " +
  r.strike +
  "，看跌 " +
  grade(r.put_gex) +
  "，看涨 " +
  grade(r.call_gex) +
  "，净额 " +
  grade(r.net_gex);

export function UsGexProfileChart({ structure, located, locate }: Props) {
  const theme = useTerminalStore((s) => s.opticTheme);
  const colors = useTerminalStore((s) => s.colorScheme);
  const palette = useMemo(() => getThemeColors(theme, colors), [theme, colors]);
  const box = useRef<HTMLDivElement>(null);
  const [{ width, height }, resize] = useState({ width: 200, height: 232 });
  const [hover, setHover] = useState<number | null>(null);
  const [focus, setFocus] = useState<number | null>(null);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const measure = () => {
      if (el.clientWidth > 0 && el.clientHeight > 0)
        resize({ width: el.clientWidth, height: el.clientHeight });
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const rows = useMemo(
    () => profileRows(structure.per_strike ?? [], structure.spot_price || structure.spot, height),
    [structure, height]
  );
  const peak = Math.max(
    1,
    ...rows.flatMap((row) =>
      [row.put_gex, row.call_gex, row.net_gex].map((v) => (Number.isFinite(v) ? Math.abs(v!) : 0))
    )
  );
  const left = Math.max(40, ...rows.map((row) => String(row.strike).length * 6.6 + 11));
  const scale = scaleLinear()
    .domain([-peak, peak])
    .range([left, Math.max(left + 20, width - 9)]);
  const levels = scaleBand<number>()
    .domain(rows.map((r) => r.strike))
    .range([21, height - 22])
    .padding(0.28);
  const mid = scale(0);
  const h = levels.bandwidth();
  const active = rows.find((r) => r.strike === (hover ?? focus ?? located));
  const tabStop = rows.find((r) => r.strike === (focus ?? located)) ?? rows[Math.floor(rows.length / 2)];

  function onKey(e: KeyboardEvent<SVGGElement>, index: number) {
    if (e.key === "Escape" && located != null) {
      e.stopPropagation();
      locate(null);
      return;
    }
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      if (!e.repeat) locate(rows[index].strike);
      return;
    }
    const target: Record<string, number> = {
      ArrowDown: index + 1,
      ArrowUp: index - 1,
      Home: 0,
      End: rows.length - 1,
    };
    if (!Object.hasOwn(target, e.key)) return;
    e.preventDefault();
    const buttons = box.current?.querySelectorAll<SVGGElement>('[role="button"]');
    buttons?.[Math.min(rows.length - 1, Math.max(0, target[e.key]))]?.focus();
  }

  function bar(value: number | undefined, y: number) {
    if (!value || !Number.isFinite(value)) return null;
    const end = scale(value);
    return (
      <rect
        x={Math.min(mid, end)}
        y={y}
        width={Math.max(0.5, Math.abs(end - mid))}
        height={h}
        rx={Math.min(h / 4, 4)}
        fill={value > 0 ? palette.up : palette.down}
      />
    );
  }

  return (
    <div ref={box} className="relative h-full w-full overflow-hidden bg-panel">
      {!rows.length ? (
        <div className="flex h-full flex-col items-center justify-center gap-2 text-xs text-ink2">
          <ChartBar size={24} />
          <span>
            暂无 <OptionTermTooltip term="GEX" /> 分布
          </span>
        </div>
      ) : (
        <svg
          role="group"
          aria-label="按行权价查看 GEX 分布"
          viewBox={`0 0 ${width} ${height}`}
          className="font-mono-num block h-full w-full text-[10.5px]"
        >
          <title>行权价从高到低排列，点击定位，方向键查看各档，回车固定</title>
          <text x={9} y={15} fill={palette.ink2}>
            {active ? active.strike + " · 净额" : "净 GEX"}
          </text>
          <text x={width - 9} y={15} textAnchor="end" fill={palette.ink1}>
            {grade(active ? active.net_gex : structure.total_net_gex)}
          </text>
          <line x1={mid} x2={mid} y1={21} y2={height - 22} stroke={palette.zeroLine} strokeDasharray="2 3" />
          {rows.map((row, i) => {
            const y = levels(row.strike)!;
            const pinned = located === row.strike;
            const touch = pinned || active === row;
            const hasSides = Number.isFinite(row.call_gex) || Number.isFinite(row.put_gex);
            return (
              <g
                key={row.strike}
                role="button"
                className="cursor-pointer outline-none"
                tabIndex={row === tabStop ? 0 : -1}
                aria-label={(pinned ? "取消定位，" : "定位，") + summary(row)}
                aria-pressed={pinned}
                onKeyDown={(e) => onKey(e, i)}
                onFocus={() => setFocus(row.strike)}
                onBlur={() => setFocus(null)}
                onPointerMove={(e) => {
                  if (e.pointerType !== "touch") setHover(row.strike);
                }}
                onPointerLeave={() => setHover(null)}
                onClick={() => locate(row.strike)}
              >
                <rect
                  x={1}
                  y={y - (levels.step() - h) / 2}
                  width={width - 2}
                  height={levels.step()}
                  rx={5}
                  fill={palette.optic}
                  fillOpacity={touch ? 0.13 : 0}
                  stroke={focus === row.strike ? palette.optic : "none"}
                />
                <text
                  x={left - 6}
                  y={y + h / 2}
                  dominantBaseline="central"
                  textAnchor="end"
                  fill={touch ? palette.optic : palette.axisText}
                >
                  {row.strike}
                </text>
                <g opacity={touch ? 1 : 0.77}>
                  {hasSides ? (
                    <>
                      {bar(row.put_gex, y)}
                      {bar(row.call_gex, y)}
                    </>
                  ) : (
                    bar(row.net_gex, y)
                  )}
                </g>
              </g>
            );
          })}
          <text x={9} y={height - 8} fill={palette.down}>
            {active ? "看跌 " + grade(active.put_gex) : "← 看跌"}
          </text>
          <text x={width - 9} y={height - 8} textAnchor="end" fill={palette.up}>
            {active ? "看涨 " + grade(active.call_gex) : "看涨 →"}
          </text>
        </svg>
      )}
    </div>
  );
}

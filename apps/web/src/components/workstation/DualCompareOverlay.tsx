"use client";

import { useEffect, useMemo, useRef } from "react";
import {
  CategoryScale,
  Chart,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  Tooltip,
} from "chart.js";
import { ArrowLeftRight } from "lucide-react";
import { useQuoteClock } from "@/hooks/useQuoteClock";
import { fmtPct } from "@/lib/formatters";
import { getThemeColors } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { LiveTick, OpticTheme, UniversalKlineResponse } from "@/types/terminal";
import { relativeSeries } from "./relativeSeries";

Chart.register(CategoryScale, LinearScale, LineController, LineElement, PointElement, Tooltip);

interface Props {
  primary: UniversalKlineResponse | null;
  secondary: UniversalKlineResponse | null;
  primaryTick?: LiveTick;
  secondaryTick?: LiveTick;
  opticTheme: OpticTheme;
  swap: () => void;
}

const font = { family: "'JetBrains Mono', monospace", size: 10 };

function Reading({ name, value, first }: { name: string; value: number; first?: boolean }) {
  return (
    <span className="flex items-center gap-1.5 whitespace-nowrap">
      <span className={first ? "size-2 rounded-full bg-optic" : "size-2 rotate-45 rounded-sm bg-gold"} />
      <span className="font-medium text-ink1">{name}</span>
      <b className={"font-mono-num " + (value > 0 ? "text-up" : value < 0 ? "text-down" : "text-ink1")}>
        {fmtPct(value)}
      </b>
    </span>
  );
}

export function DualCompareOverlay({
  primary,
  secondary,
  primaryTick,
  secondaryTick,
  opticTheme,
  swap,
}: Props) {
  const scheme = useTerminalStore((s) => s.colorScheme);
  const ref = useRef<HTMLCanvasElement>(null);
  const now = useQuoteClock();
  const result = useMemo(
    () => relativeSeries(primary, secondary, primaryTick, secondaryTick, now),
    [primary, secondary, primaryTick, secondaryTick, now]
  );
  const a = primary?.name || primary?.code || "主图";
  const b = secondary?.name || secondary?.code || "对比股";

  useEffect(() => {
    if (!ref.current || "reason" in result) return;
    const pal = getThemeColors(opticTheme, scheme);
    const { points } = result;
    const chart = new Chart(ref.current, {
      type: "line",
      data: {
        labels: points.map((p) => p.day),
        datasets: [
          {
            label: a,
            data: points.map((p) => p.a),
            borderColor: pal.optic,
            backgroundColor: pal.optic,
            borderWidth: 2,
          },
          {
            label: b,
            data: points.map((p) => p.b),
            borderColor: pal.gold,
            backgroundColor: pal.gold,
            borderWidth: 1.65,
            borderDash: [5, 2],
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        spanGaps: false,
        interaction: { mode: "index", intersect: false },
        elements: { point: { radius: result.count < 5 || result.gaps ? 2 : 0, hoverRadius: 3 } },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: pal.tooltipBg,
            titleColor: pal.tooltipText,
            bodyColor: pal.tooltipBody,
            titleFont: font,
            bodyFont: font,
            callbacks: { label: (r) => r.dataset.label + "  " + fmtPct(r.parsed.y) },
          },
        },
        scales: {
          x: {
            grid: { display: false },
            border: { display: false },
            ticks: {
              maxTicksLimit: 5,
              maxRotation: 0,
              font,
              color: pal.axisText,
              callback: (_, i) => points[i]?.day.slice(2).replaceAll("-", ".") ?? "",
            },
          },
          y: {
            beginAtZero: true,
            border: { display: false },
            grid: { color: (c) => (c.tick.value === 0 ? pal.zeroLine : pal.grid) },
            ticks: { maxTicksLimit: 4, color: pal.axisText, font, callback: (v) => v + "%" },
          },
        },
      },
    });
    return () => chart.destroy();
  }, [result, opticTheme, scheme, a, b]);

  if ("reason" in result)
    return (
      <p role="status" className="mx-2 rounded-xl bg-subtle py-3 text-center text-xs text-ink2">
        {result.reason}
      </p>
    );
  const spread = result.a - result.b;
  return (
    <figure className="mx-2 mt-1 shrink-0 rounded-xl bg-panel px-3 pb-1 pt-2 text-[11px]">
      <figcaption className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <Reading first name={a} value={result.a} />
        <button
          type="button"
          onClick={swap}
          aria-label="互换两只股票"
          title="互换两只股票"
          className="rounded-lg bg-subtle px-2 py-1 text-ink2 hover:text-optic"
        >
          <ArrowLeftRight size={13} />
        </button>
        <Reading name={b} value={result.b} />
        <span className="ml-auto text-ink2">
          {Math.abs(spread) < 0.005 ? (
            "区间涨幅相同"
          ) : (
            <>
              {spread > 0 ? a : b} 领先
              <b className="font-mono-num px-1 text-ink1">{Math.abs(spread).toFixed(2)}</b>个百分点
            </>
          )}
        </span>
      </figcaption>
      <div className="relative h-[104px] w-full">
        <canvas ref={ref} role="img" aria-label={a + "与" + b + "自" + result.start + "起的区间涨跌幅"} />
      </div>
      <div className="flex flex-wrap items-center gap-1.5 pb-1 text-[10px] text-ink2">
        <span className="font-mono-num">
          {result.start} — {result.end}
        </span>
        <span>
          共 {result.count} 期 · {result.adjusted ? "前复权" : "不复权"}
          {result.live ? " · 盘中快照" : ""}
        </span>
        {result.gaps && <span className="text-gold">缺失区间已断开</span>}
      </div>
    </figure>
  );
}

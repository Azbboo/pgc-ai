"use client";

import { useEffect, useRef } from "react";
import {
  Chart,
  BarController,
  BarElement,
  CategoryScale,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  Tooltip,
} from "chart.js";
import type { ApiDailyReaction } from "@pgc-ai/api-contract";
import { getThemeColors } from "@/lib/themeColors";
import { fmtPct } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import css from "./StockResearch.module.css";

Chart.register(
  BarController,
  BarElement,
  CategoryScale,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  Tooltip
);
const font = { family: "JetBrains Mono, monospace", size: 10 };

export function EventCompare({
  name,
  series,
  day,
}: {
  name: string;
  series: ApiDailyReaction[];
  day?: string | null;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const optic = useTerminalStore((s) => s.opticTheme);
  const scheme = useTerminalStore((s) => s.colorScheme);
  const market = series.some((d) => d.sh_pct != null);
  useEffect(() => {
    if (!ref.current || !series.length) return;
    const pal = getThemeColors(optic, scheme);
    const chart = new Chart<"line" | "bar">(ref.current, {
      data: {
        labels: series.map((d) => d.day.slice(5)),
        datasets: [
          {
            type: "line",
            label: "上证指数",
            data: series.map((d) => d.sh_pct),
            borderColor: pal.optic,
            borderWidth: 1.8,
            pointRadius: 2,
            pointHoverRadius: 4,
            pointBackgroundColor: pal.optic,
            spanGaps: false,
            tension: 0.22,
          },
          {
            type: "bar",
            label: name,
            data: series.map((d) => d.close_pct),
            maxBarThickness: 24,
            borderRadius: 4,
            backgroundColor: series.map((d) => {
              const alpha = d.day === day ? 1 : 0.48;
              return !d.close_pct ? pal.ink2 : d.close_pct > 0 ? pal.upRgba(alpha) : pal.downRgba(alpha);
            }),
          },
        ],
      },
      options: {
        animation: false,
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        scales: {
          x: {
            grid: { display: false },
            ticks: {
              font,
              color: (ctx) => (series[ctx.index]?.day === day ? pal.gold : pal.ink2),
              maxRotation: 0,
            },
          },
          y: {
            grid: { color: (ctx) => (ctx.tick.value ? pal.grid : pal.zeroLine) },
            ticks: { font, maxTicksLimit: 5, color: pal.ink2, callback: (v) => v + "%" },
          },
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: pal.tooltipBg,
            bodyColor: pal.tooltipBody,
            titleColor: pal.tooltipText,
            callbacks: {
              label: (item) => item.dataset.label + "  " + fmtPct(item.parsed.y),
              title: (items) => series[items[0]?.dataIndex]?.day ?? "",
            },
          },
        },
      },
    });
    return () => chart.destroy();
  }, [series, day, name, optic, scheme]);
  if (!series.length) return null;
  const event = series.find((d) => d.day === day);
  const excess = event?.close_pct != null && event.sh_pct != null ? event.close_pct - event.sh_pct : null;
  return (
    <figure className="space-y-2">
      <figcaption className="flex flex-wrap items-center gap-2 text-[11px]">
        <b>每日涨跌 · {name}</b>
        <span className="mr-auto text-optic">{market ? "折线为上证指数" : "缺少上证同期记录"}</span>
        {excess != null && (
          <span>
            核对日较上证{" "}
            <b className="font-mono-num">
              {excess > 0 ? "+" : ""}
              {excess.toFixed(2)}
            </b>{" "}
            个百分点
          </span>
        )}
      </figcaption>
      <div className="relative h-36">
        <canvas ref={ref} aria-label={name + "与上证指数涨跌对照"} />
      </div>
      <details className={css.caption}>
        <summary className="cursor-pointer">逐日核对 · 前后各最多五个交易日</summary>
        <table className="w-full text-right font-mono-num">
          <thead>
            <tr>
              <th>交易日</th>
              <th>{name}</th>
              <th>上证指数</th>
            </tr>
          </thead>
          <tbody>
            {series.map((d) => (
              <tr key={d.day} className={day === d.day ? "text-gold" : ""}>
                <td>{d.day}</td>
                <td>{fmtPct(d.close_pct)}</td>
                <td>{fmtPct(d.sh_pct)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}

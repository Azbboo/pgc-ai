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
import { getThemeColors } from "@/lib/themeColors";
import { fmtPct } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { minuteAxis, minuteValues, type LineRow } from "./minuteModel";

Chart.register(CategoryScale, LinearScale, LineController, LineElement, PointElement, Tooltip);

export function CompareChart({
  rows,
  stamps,
  cursor,
  selected,
  onMove,
  expanded,
  daily = false,
  markers,
  label,
  missing,
}: {
  daily?: boolean;
  markers?: Map<string, "news" | "shift" | "both">;
  label?: string;
  missing?: string;
  rows: LineRow[];
  stamps: string[];
  cursor: string;
  selected: string;
  expanded?: boolean;
  onMove: (time: string) => void;
}) {
  const element = useRef<HTMLCanvasElement>(null);
  const current = useRef<Chart<"line"> | null>(null);
  const point = useRef(cursor);
  const colors = useTerminalStore((s) => s.colorScheme);
  const theme = useTerminalStore((s) => s.opticTheme);
  const axis = useMemo(() => (daily ? stamps : minuteAxis(stamps)), [stamps, daily]);
  const visible = rows.some((row) => [...row.points.values()].some((p) => p.pct_chg != null));
  useEffect(() => {
    if (!element.current || !visible) return;
    const pal = getThemeColors(theme, colors);
    const chart = new Chart<"line">(element.current, {
      type: "line",
      data: {
        labels: daily ? axis.map((t) => t.slice(5)) : axis,
        datasets: rows.map((row) => {
          const data = minuteValues(axis, row.points);
          return {
            label: row.name,
            data,
            borderColor: row.color,
            backgroundColor: row.color,
            borderWidth: row.code === selected ? 2.5 : 1.6,
            spanGaps: false,
            tension: 0,
            pointStyle: data.map((_, i) => (markers?.get(axis[i]) === "shift" ? "rectRot" : "circle")),
            pointHoverRadius: 4,
            pointRadius: data.map((_, i) =>
              markers?.has(axis[i])
                ? 3.5
                : axis.length < 12 || (data[i - 1] == null && data[i + 1] == null)
                  ? 2.5
                  : 0
            ),
          };
        }),
      },
      plugins: [
        {
          id: "timeCursor",
          afterDatasetsDraw({ ctx, scales, chartArea }) {
            if (markers?.size) {
              ctx.save();
              for (const [t, kind] of markers) {
                const pos = axis.indexOf(t);
                if (pos < 0) continue;
                const mx = scales.x.getPixelForValue(pos);
                ctx.fillStyle = kind === "shift" ? pal.optic : pal.gold;
                ctx.beginPath();
                ctx.arc(mx, chartArea.top - 5, 3, 0, Math.PI * 2);
                ctx.fill();
                if (kind === "both") {
                  ctx.fillStyle = pal.optic;
                  ctx.beginPath();
                  ctx.arc(mx, chartArea.top - 13, 3, 0, Math.PI * 2);
                  ctx.fill();
                }
              }
              ctx.restore();
            }
            const index = axis.indexOf(point.current);
            if (index < 0) return;
            const x = scales.x.getPixelForValue(index);
            ctx.save();
            ctx.strokeStyle = pal.axisText;
            ctx.setLineDash([3, 4]);
            ctx.beginPath();
            ctx.moveTo(x, chartArea.top);
            ctx.lineTo(x, chartArea.bottom);
            ctx.stroke();
            ctx.restore();
          },
        },
      ],
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        layout: { padding: { top: markers?.size ? 16 : 0 } },
        interaction: { mode: "index", intersect: false },
        onClick(e, _items, c) {
          const idx = e.x == null ? null : c.scales.x.getValueForPixel(e.x);
          if (idx != null && stamps.includes(axis[idx])) onMove(axis[idx]);
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: pal.tooltipBg,
            titleColor: pal.tooltipText,
            bodyColor: pal.tooltipBody,
            callbacks: { label: (ctx) => " " + ctx.dataset.label + "  " + fmtPct(ctx.parsed.y) },
          },
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: {
              maxTicksLimit: 8,
              color: pal.axisText,
              font: { size: 10, family: "JetBrains Mono, monospace" },
            },
          },
          y: {
            grid: { color: pal.grid },
            ticks: {
              maxTicksLimit: 6,
              color: pal.axisText,
              font: { size: 10, family: "JetBrains Mono, monospace" },
              callback: (v) => v + "%",
            },
          },
        },
      },
    });
    current.current = chart;
    return () => {
      current.current = null;
      chart.destroy();
    };
  }, [axis, colors, theme, rows, stamps, onMove, selected, visible, daily, markers]);
  useEffect(() => {
    point.current = cursor;
    current.current?.draw();
  }, [cursor]);

  return (
    <div className={expanded ? "relative h-64" : "relative h-44"}>
      {visible ? (
        <canvas ref={element} aria-label={label ?? "板块分时涨跌"} />
      ) : (
        <p className="grid h-full place-items-center px-6 text-center text-xs text-ink2" role="status">
          {missing ??
            (stamps.length
              ? "各时点成分股行情不齐，已保留实际覆盖数量。"
              : "当天没有可核对的成分股分时记录。")}
        </p>
      )}
    </div>
  );
}

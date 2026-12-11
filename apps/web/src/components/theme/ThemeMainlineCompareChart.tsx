"use client";

import { useEffect, useRef } from "react";
import {
  CategoryScale,
  Chart,
  Legend,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  Tooltip,
} from "chart.js";
import { fmtPct } from "@/lib/formatters";
import type { MainlinesComparePayload } from "@/lib/sectorResonanceApi";
import { getThemeColors } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";

Chart.register(CategoryScale, LinearScale, LineController, LineElement, PointElement, Tooltip, Legend);

interface ThemeMainlineCompareChartProps {
  data: MainlinesComparePayload | null;
  loading: boolean;
  days: number;
  selectedCode: string;
  onChangeDays: (days: number) => void;
  onSelectSector: (code: string) => void;
}

/** Synchronized Multi-Mainline Rotation Comparison Chart (dynamic Top 5~6 market mainlines). */
export function ThemeMainlineCompareChart({
  data,
  loading,
  days,
  selectedCode,
  onChangeDays,
  onSelectSector,
}: ThemeMainlineCompareChartProps) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const chartRef = useRef<Chart | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    chartRef.current?.destroy();
    chartRef.current = null;
    if (!data || data.mainlines.length === 0) return;

    const pal = getThemeColors(opticTheme, colorScheme);
    const datasets = [
      ...data.mainlines.map((m) => ({
        label: m.sector_name,
        data: m.cum_series,
        borderColor: m.color,
        borderWidth: m.sector_code === selectedCode ? 3 : 1.9,
        pointRadius: 0,
        pointHoverRadius: 4,
        tension: 0.22,
      })),
      {
        label: `${data.benchmark_name}(基准)`,
        data: data.benchmark_series,
        borderColor: pal.axisText,
        borderDash: [5, 4],
        borderWidth: 1.3,
        pointRadius: 0,
        tension: 0.2,
      },
    ];

    chartRef.current = new Chart(canvas, {
      type: "line",
      data: { labels: data.mmdd_labels, datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: pal.tooltipBg,
            borderColor: pal.tooltipBorder,
            borderWidth: 1,
            titleColor: pal.tooltipText,
            bodyColor: pal.tooltipBody,
            callbacks: {
              label: (ctx) =>
                ` ${ctx.dataset.label}: ${Number(ctx.parsed.y ?? 0) >= 0 ? "+" : ""}${Number(ctx.parsed.y ?? 0).toFixed(2)}%`,
            },
          },
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: { color: pal.axisText, maxTicksLimit: 10, font: { size: 9.5, family: "'JetBrains Mono', monospace" } },
          },
          y: {
            grid: { color: pal.grid },
            ticks: {
              color: pal.axisText,
              font: { size: 9.5, family: "'JetBrains Mono', monospace" },
              callback: (v) => `${Number(v) > 0 ? "+" : ""}${v}%`,
            },
          },
        },
      },
    });

    return () => {
      chartRef.current?.destroy();
      chartRef.current = null;
    };
  }, [data, selectedCode, opticTheme, colorScheme]);

  return (
    <section className="panel-card p-3">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="text-xs font-bold text-ink1">当下真主线轮动走势对比（点击图例直接切换右侧深钻）</div>
          <div className="text-[10.5px] text-ink2">起点归零同图对比，一眼看清近期谁在起势接棒、谁在高位退潮</div>
        </div>
        <div className="inline-flex items-center rounded-md border border-hairline bg-subtle p-0.5 text-[10.5px]">
          {[5, 10, 20, 40].map((d) => (
            <button
              key={d}
              type="button"
              onClick={() => onChangeDays(d)}
              className={`rounded px-2 py-0.5 font-medium transition-colors ${
                days === d ? "bg-optic font-semibold text-slate-950" : "text-ink2 hover:text-ink1"
              }`}
            >
              近{d}日
            </button>
          ))}
        </div>
      </div>

      {data && data.mainlines.length > 0 && (
        <div className="mb-2 flex flex-wrap items-center gap-1.5">
          {data.mainlines.map((m) => {
            const active = m.sector_code === selectedCode;
            return (
              <button
                key={m.sector_code}
                type="button"
                onClick={() => onSelectSector(m.sector_code)}
                className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-[11px] transition-colors ${
                  active
                    ? "border-optic bg-optic/15 font-semibold text-ink1"
                    : "border-hairline bg-subtle/70 text-ink2 hover:border-optic/50 hover:text-ink1"
                }`}
              >
                <span className="inline-block h-2 w-2 rounded-full" style={{ backgroundColor: m.color }} />
                <span>{m.sector_name}</span>
                <span className={`font-mono-num font-bold ${m.cum_window_pct >= 0 ? "text-up" : "text-down"}`}>
                  {fmtPct(m.cum_window_pct)}
                </span>
              </button>
            );
          })}
        </div>
      )}

      <div className="h-[195px] w-full">
        {loading && !data ? (
          <div className="flex h-full items-center justify-center text-xs text-ink2">正在生成多主线轮动走势...</div>
        ) : (
          <canvas ref={canvasRef} />
        )}
      </div>
    </section>
  );
}

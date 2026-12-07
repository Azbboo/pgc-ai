"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  BarController,
  BarElement,
  CategoryScale,
  Chart,
  Filler,
  Legend,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  Tooltip,
} from "chart.js";
import { getThemeColors } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { OpticTheme, StrategyPerformancePayload } from "@/types/terminal";

Chart.register(
  CategoryScale,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  BarController,
  BarElement,
  Tooltip,
  Legend,
  Filler
);

interface StrategyEquityChartProps {
  data: StrategyPerformancePayload;
  opticTheme: OpticTheme;
  focusedStrategyId?: string | null;
}

/** One-Chart #1-B: Dual-Track 100万 Disciplined Portfolio Equity Race vs Unconstrained & Market Benchmarks. */
export function StrategyEquityChart({ data, opticTheme, focusedStrategyId }: StrategyEquityChartProps) {
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const [mode, setMode] = useState<"disc" | "raw_vs_disc" | "daily_bar">("disc");
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const chartRef = useRef<Chart | null>(null);

  const timeline = useMemo(() => {
    const dates = Array.from(
      new Set(data.equity_series.flatMap((s) => s.points.map((p) => p.trade_date)))
    ).sort();
    return dates;
  }, [data.equity_series]);

  const focusedSeries = useMemo(() => {
    if (focusedStrategyId) {
      const hit = data.equity_series.find((s) => s.strategy_id === focusedStrategyId && s.status === "ACTIVE");
      if (hit) return hit;
    }
    return data.equity_series.find((s) => s.status === "ACTIVE") ?? data.equity_series[0] ?? null;
  }, [data.equity_series, focusedStrategyId]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || timeline.length === 0) return;
    chartRef.current?.destroy();
    chartRef.current = null;

    const pal = getThemeColors(opticTheme, colorScheme);
    const palette = [pal.up, pal.gold, pal.optic, pal.purple, pal.down, pal.upLight, "#a78bfa", pal.downLight];
    const isLight = pal.isLight;
    const gridCol = pal.grid;
    const textCol = pal.axisText;
    const tooltipStyle = {
      backgroundColor: pal.tooltipBg,
      borderColor: pal.tooltipBorder,
      borderWidth: 1,
      titleColor: pal.tooltipText,
      bodyColor: pal.tooltipBody,
      padding: 10,
      cornerRadius: 8,
      boxPadding: 4,
      usePointStyle: true,
      titleFont: { size: 11, weight: "bold" as const },
      bodyFont: { size: 10.5, family: "'JetBrains Mono', monospace" },
    };

    const ctx2d = canvas.getContext("2d");
    const discGrad = ctx2d
      ? (() => {
          const g = ctx2d.createLinearGradient(0, 0, 0, 220);
          g.addColorStop(0, pal.upRgba(0.26));
          g.addColorStop(0.75, pal.upRgba(0.04));
          g.addColorStop(1, pal.upRgba(0.0));
          return g;
        })()
      : pal.upRgba(0.1);
    const labels = timeline.map((d) => d.slice(5));

    const benchMap = new Map(data.benchmark_curve.map((b) => [b.trade_date, b]));

    if (mode === "daily_bar" && focusedSeries) {
      const pMap = new Map(focusedSeries.points.map((p) => [p.trade_date, p]));
      const vals = timeline.map((td) => pMap.get(td)?.day_signal_pct ?? 0);
      chartRef.current = new Chart(canvas, {
        type: "bar",
        data: {
          labels,
          datasets: [
            {
              label: `${focusedSeries.label} 每日精选次日收益(%)`,
              data: vals,
              backgroundColor: vals.map((v) => (v >= 0 ? pal.upRgba(0.78) : pal.downRgba(0.78))),
              borderRadius: 3,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          animation: false,
          plugins: {
            legend: { labels: { color: textCol, font: { size: 10.5 } } },
            tooltip: {
              ...tooltipStyle,
              callbacks: {
                label: (ctx) => ` ${ctx.dataset.label}: ${Number(ctx.parsed.y ?? 0) >= 0 ? "+" : ""}${Number(ctx.parsed.y ?? 0).toFixed(2)}%`,
              },
            },
          },
          scales: {
            x: { grid: { display: false }, ticks: { color: textCol, maxTicksLimit: 10, font: { size: 9.5, family: "'JetBrains Mono', monospace" } } },
            y: {
              grid: { color: gridCol },
              ticks: { color: textCol, font: { size: 9.5, family: "'JetBrains Mono', monospace" }, callback: (v) => `${v}%` },
            },
          },
        },
      });
    } else if (mode === "raw_vs_disc" && focusedSeries) {
      const pMap = new Map(focusedSeries.points.map((p) => [p.trade_date, p]));
      let lastDisc = 0;
      let lastRaw = 0;
      let lastSh = 0;
      const discArr: number[] = [];
      const rawArr: number[] = [];
      const shArr: number[] = [];
      for (const td of timeline) {
        const pt = pMap.get(td);
        if (pt) {
          lastDisc = pt.disc_return_pct;
          lastRaw = pt.raw_return_pct;
        }
        const bp = benchMap.get(td);
        if (bp) lastSh = bp.sh_return_pct;
        discArr.push(lastDisc);
        rawArr.push(lastRaw);
        shArr.push(lastSh);
      }

      chartRef.current = new Chart(canvas, {
        type: "line",
        data: {
          labels,
          datasets: [
            {
              label: `${focusedSeries.label} · 100万情绪控仓版(%)`,
              data: discArr,
              borderColor: pal.up,
              backgroundColor: discGrad,
              borderWidth: 2.4,
              fill: true,
              pointRadius: 0,
              pointHoverRadius: 4.5,
              tension: 0.26,
            },
            {
              label: `${focusedSeries.label} · 无风控满仓版(%)`,
              data: rawArr,
              borderColor: pal.gold,
              borderWidth: 1.8,
              borderDash: [4, 3],
              pointRadius: 0,
              pointHoverRadius: 4,
              tension: 0.25,
            },
            {
              label: "上证基准(%)",
              data: shArr,
              borderColor: "#94a3b8",
              borderWidth: 1.4,
              borderDash: [2, 2],
              pointRadius: 0,
              tension: 0.2,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          animation: false,
          interaction: { mode: "index", intersect: false },
          plugins: {
            legend: { position: "top", align: "start", labels: { color: textCol, boxWidth: 12, font: { size: 10.5 } } },
            tooltip: {
              ...tooltipStyle,
              callbacks: {
                label: (ctx) => ` ${ctx.dataset.label}: ${Number(ctx.parsed.y ?? 0) >= 0 ? "+" : ""}${Number(ctx.parsed.y ?? 0).toFixed(2)}%`,
              },
            },
          },
          scales: {
            x: { grid: { display: false }, ticks: { color: textCol, maxTicksLimit: 10, font: { size: 9.5, family: "'JetBrains Mono', monospace" } } },
            y: {
              grid: { color: gridCol },
              ticks: { color: textCol, font: { size: 9.5, family: "'JetBrains Mono', monospace" }, callback: (v) => `${v}%` },
            },
          },
        },
      });
    } else {
      // Multi-strategy race: all ACTIVE + SHADOW strategies vs SH benchmark
      const datasets = data.equity_series.map((ser, idx) => {
        const pMap = new Map(ser.points.map((p) => [p.trade_date, p]));
        let lastVal = 0;
        const vals = timeline.map((td) => {
          const hit = pMap.get(td);
          if (hit) lastVal = hit.disc_return_pct;
          return lastVal;
        });
        const isFocused = focusedStrategyId && ser.strategy_id === focusedStrategyId;
        const isShadow = ser.status === "SHADOW";
        return {
          label: ser.label,
          data: vals,
          borderColor: palette[idx % palette.length],
          borderWidth: isFocused ? 2.8 : isShadow ? 1.8 : 1.7,
          borderDash: isShadow ? [5, 3] : [],
          pointRadius: 0,
          pointHoverRadius: 4,
          tension: 0.25,
        };
      });

      let lastSh = 0;
      const shVals = timeline.map((td) => {
        const bp = benchMap.get(td);
        if (bp) lastSh = bp.sh_return_pct;
        return lastSh;
      });
      datasets.push({
        label: "上证基准",
        data: shVals,
        borderColor: isLight ? "#64748b" : "#94a3b8",
        borderWidth: 1.4,
        borderDash: [3, 3],
        pointRadius: 0,
        pointHoverRadius: 3.5,
        tension: 0.2,
      });

      chartRef.current = new Chart(canvas, {
        type: "line",
        data: { labels, datasets },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          animation: false,
          interaction: { mode: "index", intersect: false },
          plugins: {
            legend: { position: "top", align: "start", labels: { color: textCol, boxWidth: 10, font: { size: 10 } } },
            tooltip: {
              ...tooltipStyle,
              callbacks: {
                label: (ctx) => ` ${ctx.dataset.label}: ${Number(ctx.parsed.y ?? 0) >= 0 ? "+" : ""}${Number(ctx.parsed.y ?? 0).toFixed(2)}%`,
              },
            },
          },
          scales: {
            x: { grid: { display: false }, ticks: { color: textCol, maxTicksLimit: 10, font: { size: 9.5, family: "'JetBrains Mono', monospace" } } },
            y: {
              grid: { color: gridCol },
              ticks: { color: textCol, font: { size: 9.5, family: "'JetBrains Mono', monospace" }, callback: (v) => `${v}%` },
            },
          },
        },
      });
    }

    return () => {
      chartRef.current?.destroy();
      chartRef.current = null;
    };
  }, [data, timeline, mode, focusedStrategyId, focusedSeries, opticTheme, colorScheme]);

  return (
    <div className="panel-card flex flex-col p-3">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="text-xs font-bold text-ink1">
            双轨净值赛马图（100万纪律模拟仓 · 含情绪控仓与千二交易成本）
          </div>
          <div className="font-mono-num text-[10px] text-ink2">
            实测区间：{data.start_date || "—"} 至 {data.end_date || "—"}（{data.window_days} 个交易日，虚线为影子策略 / 基准）
          </div>
        </div>
        <div className="flex items-center gap-1 rounded-md bg-subtle p-0.5 text-[10.5px]">
          <button
            type="button"
            onClick={() => setMode("disc")}
            className={`rounded px-2 py-0.5 font-medium ${mode === "disc" ? "bg-panel text-ink1 font-semibold" : "text-ink2 hover:text-ink1"}`}
          >
            7策略赛马
          </button>
          <button
            type="button"
            onClick={() => setMode("raw_vs_disc")}
            className={`rounded px-2 py-0.5 font-medium ${mode === "raw_vs_disc" ? "bg-panel text-ink1 font-semibold" : "text-ink2 hover:text-ink1"}`}
          >
            控仓vs满仓
          </button>
          <button
            type="button"
            onClick={() => setMode("daily_bar")}
            className={`rounded px-2 py-0.5 font-medium ${mode === "daily_bar" ? "bg-panel text-ink1 font-semibold" : "text-ink2 hover:text-ink1"}`}
          >
            每日收益柱
          </button>
        </div>
      </div>

      <div className="relative h-[220px] w-full">
        {timeline.length > 0 ? (
          <canvas ref={canvasRef} />
        ) : (
          <div className="flex h-full items-center justify-center text-xs text-ink2">
            暂无已验真收益曲线，请先同步历史行情。
          </div>
        )}
      </div>
    </div>
  );
}

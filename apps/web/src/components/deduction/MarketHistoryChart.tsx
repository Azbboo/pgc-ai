"use client";

import { useEffect, useRef, useState } from "react";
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
import { CalendarRange } from "lucide-react";
import { api } from "@/lib/api";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { IndexHistoryPoint } from "@/types/terminal";

Chart.register(
  LineController,
  LineElement,
  PointElement,
  BarController,
  BarElement,
  CategoryScale,
  LinearScale,
  Tooltip,
  Legend,
  Filler
);

const DAY_CHOICES = [20, 60, 120] as const;

/** Compact multi-month (20 / 60 / 120 trading days) REAL A-Share index & volume review chart. */
export function MarketHistoryChart({ selectedIso }: { selectedIso?: string }) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const [days, setDays] = useState<20 | 60 | 120>(60);
  const [series, setSeries] = useState<IndexHistoryPoint[]>([]);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const chartRef = useRef<Chart | null>(null);

  useEffect(() => {
    let alive = true;
    api
      .indexHistory(days)
      .then((res) => alive && setSeries(res))
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [days]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || series.length === 0) return;
    if (chartRef.current) {
      chartRef.current.destroy();
      chartRef.current = null;
    }

    const isLight = opticTheme === "daylight";
    const gridCol = isLight ? "rgba(15,23,42,0.06)" : "rgba(148,163,184,0.08)";
    const txtCol = isLight ? "#475569" : "#94a3b8";
    const tooltipBg = isLight ? "rgba(255,255,255,0.96)" : "rgba(9,13,22,0.95)";
    const tooltipBorder = isLight ? "rgba(15,23,42,0.14)" : "rgba(148,163,184,0.24)";
    const tooltipTitle = isLight ? "#0f172a" : "#f1f5f9";
    const tooltipBody = isLight ? "#334155" : "#cbd5e1";

    const ctx2d = canvas.getContext("2d");
    const lineGrad = ctx2d
      ? (() => {
          const g = ctx2d.createLinearGradient(0, 0, 0, 170);
          g.addColorStop(0, "rgba(242,54,69,0.22)");
          g.addColorStop(1, "rgba(242,54,69,0.0)");
          return g;
        })()
      : "rgba(242,54,69,0.08)";

    chartRef.current = new Chart(canvas, {
      data: {
        labels: series.map((p) => p.d),
        datasets: [
          {
            type: "line",
            label: "上证指数",
            data: series.map((p) => p.shClose),
            borderColor: "#f23645",
            backgroundColor: lineGrad,
            fill: true,
            borderWidth: 2,
            pointRadius: series.map((p) => (p.iso === selectedIso ? 4.5 : 0)),
            pointHoverRadius: 4.5,
            pointBackgroundColor: "#38bdf8",
            pointBorderColor: "#ffffff",
            pointBorderWidth: 1.5,
            tension: 0.22,
            yAxisID: "y",
          },
          {
            type: "bar",
            label: "上证成交额(亿)",
            data: series.map((p) => p.amtYi),
            borderRadius: 2,
            backgroundColor: series.map((p) =>
              p.iso === selectedIso
                ? "rgba(56,189,248,0.72)"
                : p.shPct >= 0
                ? "rgba(242,54,69,0.28)"
                : "rgba(8,153,129,0.28)"
            ),
            yAxisID: "y1",
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: {
            position: "top",
            align: "start",
            labels: { color: txtCol, boxWidth: 10, padding: 8, font: { size: 10 } },
          },
          tooltip: {
            backgroundColor: tooltipBg,
            borderColor: tooltipBorder,
            borderWidth: 1,
            titleColor: tooltipTitle,
            bodyColor: tooltipBody,
            padding: 10,
            cornerRadius: 8,
            boxPadding: 4,
            usePointStyle: true,
            titleFont: { size: 11, weight: "bold" },
            bodyFont: { size: 10.5, family: "'JetBrains Mono', monospace" },
          },
        },
        scales: {
          x: {
            ticks: { color: txtCol, maxTicksLimit: 10, font: { size: 10, family: "'JetBrains Mono', monospace" } },
            grid: { display: false },
          },
          y: {
            position: "left",
            ticks: { color: txtCol, font: { size: 10, family: "'JetBrains Mono', monospace" } },
            grid: { color: gridCol },
          },
          y1: {
            position: "right",
            ticks: { color: txtCol, font: { size: 10, family: "'JetBrains Mono', monospace" } },
            grid: { display: false },
          },
        },
      },
    });

    return () => {
      if (chartRef.current) {
        chartRef.current.destroy();
        chartRef.current = null;
      }
    };
  }, [series, opticTheme, selectedIso]);

  const latest = series[series.length - 1];
  const first = series[0];
  const periodPct =
    latest && first && first.shClose > 0
      ? (((latest.shClose - first.shClose) / first.shClose) * 100).toFixed(2)
      : "0.00";

  return (
    <div className="flex h-full flex-col">
      <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="flex items-center gap-1.5 font-bold text-ink1">
            <CalendarRange className="h-3.5 w-3.5 text-optic" />
            大盘指数与两市量能复盘
          </span>
          {latest && (
            <span className="font-mono-num text-[11px] text-ink2">
              近{days}日上证{" "}
              <b className={Number(periodPct) >= 0 ? "text-up" : "text-down"}>
                {Number(periodPct) >= 0 ? "+" : ""}
                {periodPct}%
              </b>
            </span>
          )}
          <span className="hidden text-[11px] text-ink2 xl:inline">
            · 蓝柱标注当前所选复盘日（量增价涨看进攻，缩量破位控仓位）
          </span>
        </div>

        <div className="flex items-center gap-0.5 rounded bg-subtle p-0.5 text-[11px]">
          {DAY_CHOICES.map((d) => (
            <button
              key={d}
              type="button"
              onClick={() => setDays(d)}
              className={`rounded px-2 py-0.5 font-medium transition-colors ${
                days === d ? "bg-panel font-semibold text-ink1" : "text-ink2 hover:text-ink1"
              }`}
            >
              近{d}日
            </button>
          ))}
        </div>
      </div>

      <div className="relative min-h-0 flex-1">
        <canvas ref={canvasRef} />
      </div>
    </div>
  );
}

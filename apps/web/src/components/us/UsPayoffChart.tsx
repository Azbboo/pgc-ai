"use client";

import { useEffect, useRef } from "react";
import {
  CategoryScale,
  Chart,
  Filler,
  Legend,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  Tooltip,
  type Plugin,
} from "chart.js";
import type { ApiUsLabSimulateResponse } from "@pgc-ai/api-contract";
import { getThemeColors } from "@/lib/themeColors";
import { isSimResultRenderable, sanitizeFiniteSeries } from "@/lib/usLabHelpers";
import { useTerminalStore } from "@/stores/useTerminalStore";

Chart.register(
  CategoryScale,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  Tooltip,
  Legend,
  Filler
);

interface UsPayoffChartProps {
  simResult: ApiUsLabSimulateResponse | null;
  dteOffset: number;
  loading?: boolean;
  onRetry?: () => void;
}

function findGridIndex(grid: number[], target: number): number | null {
  if (!Number.isFinite(target) || grid.length < 2) return null;
  const min = grid[0];
  const max = grid[grid.length - 1];
  if (target < min || target > max) return null;
  for (let i = 0; i < grid.length - 1; i += 1) {
    const a = grid[i];
    const b = grid[i + 1];
    if ((target >= a && target <= b) || (target <= a && target >= b)) {
      const span = b - a;
      if (Math.abs(span) < 1e-9) return i;
      return i + (target - a) / span;
    }
  }
  return null;
}

export function UsPayoffChart({ simResult, dteOffset, loading = false, onRetry }: UsPayoffChartProps) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const chartRef = useRef<Pick<Chart, "destroy"> | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !isSimResultRenderable(simResult) || !simResult) {
      chartRef.current?.destroy();
      chartRef.current = null;
      return;
    }

    chartRef.current?.destroy();
    chartRef.current = null;

    const pal = getThemeColors(opticTheme, colorScheme);
    const spotGrid = sanitizeFiniteSeries(simResult.spot_grid);
    const expPnl = sanitizeFiniteSeries(simResult.expiration_pnl);
    const tnPnl = sanitizeFiniteSeries(simResult.tn_pnl);
    const spotVal = Number.isFinite(simResult.spot_price) ? simResult.spot_price : spotGrid[Math.floor(spotGrid.length / 2)];
    const breakevens = (simResult.breakevens ?? []).filter((b) => Number.isFinite(b));

    const overlayPlugin: Plugin = {
      id: "pgcUsPayoffOverlay",
      afterDatasetsDraw(chart) {
        const { ctx, chartArea, scales } = chart;
        if (!chartArea || !scales.x || !scales.y) return;

        ctx.save();
        // Horizontal zero profit line
        const zeroY = scales.y.getPixelForValue(0);
        if (zeroY >= chartArea.top && zeroY <= chartArea.bottom) {
          ctx.strokeStyle = pal.zeroLine;
          ctx.lineWidth = 1.2;
          ctx.beginPath();
          ctx.moveTo(chartArea.left, zeroY);
          ctx.lineTo(chartArea.right, zeroY);
          ctx.stroke();
        }

        // Current spot vertical line
        const spotIdx = findGridIndex(spotGrid, spotVal);
        if (spotIdx !== null) {
          const i0 = Math.floor(spotIdx);
          const i1 = Math.min(spotGrid.length - 1, i0 + 1);
          const frac = spotIdx - i0;
          const x0 = scales.x.getPixelForValue(i0);
          const x1 = scales.x.getPixelForValue(i1);
          const spotX = x0 + (x1 - x0) * frac;

          ctx.strokeStyle = pal.gold;
          ctx.lineWidth = 1.5;
          ctx.setLineDash([4, 3]);
          ctx.beginPath();
          ctx.moveTo(spotX, chartArea.top);
          ctx.lineTo(spotX, chartArea.bottom);
          ctx.stroke();
          ctx.setLineDash([]);

          ctx.fillStyle = pal.gold;
          ctx.font = "600 10px 'JetBrains Mono', monospace";
          const label = `假设 $${spotVal.toFixed(1)}`;
          const labelW = ctx.measureText(label).width;
          const lx = Math.min(chartArea.right - labelW - 4, Math.max(chartArea.left + 4, spotX + 4));
          ctx.fillText(label, lx, chartArea.top + 12);
        }

        // Breakeven markers
        for (const be of breakevens) {
          const beIdx = findGridIndex(spotGrid, be);
          if (beIdx === null) continue;
          const i0 = Math.floor(beIdx);
          const i1 = Math.min(spotGrid.length - 1, i0 + 1);
          const frac = beIdx - i0;
          const x0 = scales.x.getPixelForValue(i0);
          const x1 = scales.x.getPixelForValue(i1);
          const beX = x0 + (x1 - x0) * frac;

          ctx.strokeStyle = pal.purple;
          ctx.lineWidth = 1.2;
          ctx.setLineDash([2, 3]);
          ctx.beginPath();
          ctx.moveTo(beX, chartArea.top);
          ctx.lineTo(beX, chartArea.bottom);
          ctx.stroke();
          ctx.setLineDash([]);

          if (zeroY >= chartArea.top && zeroY <= chartArea.bottom) {
            ctx.fillStyle = pal.purple;
            ctx.beginPath();
            ctx.arc(beX, zeroY, 3.5, 0, Math.PI * 2);
            ctx.fill();
          }
        }
        ctx.restore();
      },
    };

    chartRef.current = new Chart(canvas, {
      type: "line",
      data: {
        labels: spotGrid.map((p) => p.toFixed(1)),
        datasets: [
          {
            label: "到期盈亏",
            data: expPnl,
            borderColor: pal.up,
            borderWidth: 2.2,
            pointRadius: 0,
            pointHoverRadius: 3.5,
            tension: 0.12,
            fill: {
              target: { value: 0 },
              above: pal.upRgba(0.16),
              below: pal.downRgba(0.16),
            },
          },
          {
            label: `T+${Math.max(0, Math.round(dteOffset))} 理论盈亏`,
            data: tnPnl,
            borderColor: pal.optic,
            borderWidth: 1.8,
            borderDash: [5, 3],
            pointRadius: 0,
            pointHoverRadius: 3,
            tension: 0.25,
            fill: false,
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
            align: "end",
            labels: {
              color: pal.axisText,
              boxWidth: 14,
              font: { size: 12 },
            },
          },
          tooltip: {
            backgroundColor: pal.tooltipBg,
            borderColor: pal.tooltipBorder,
            borderWidth: 1,
            titleColor: pal.tooltipText,
            bodyColor: pal.tooltipBody,
            titleFont: { family: "'JetBrains Mono', monospace", size: 11 },
            bodyFont: { family: "'JetBrains Mono', monospace", size: 11 },
            callbacks: {
              title: (items) => (items[0] ? `假设标的价格 $${items[0].label}` : ""),
              label: (item) => {
                const v = Number(item.parsed.y);
                const sign = v > 0 ? "+" : v < 0 ? "-" : "";
                return `${item.dataset.label}: ${sign}$${Math.abs(v).toFixed(2)}`;
              },
            },
          },
        },
        scales: {
          x: {
            grid: { color: pal.grid },
            ticks: {
              maxTicksLimit: 9,
              color: pal.axisText,
              font: { family: "'JetBrains Mono', monospace", size: 11 },
              callback: (_val, idx) => `$${spotGrid[idx]?.toFixed(0) ?? ""}`,
            },
          },
          y: {
            grid: { color: pal.grid },
            ticks: {
              color: pal.axisText,
              font: { family: "'JetBrains Mono', monospace", size: 11 },
              callback: (v) => {
                const num = Number(v);
                if (!Number.isFinite(num)) return "$0";
                const sign = num > 0 ? "+" : num < 0 ? "-" : "";
                return `${sign}$${Math.abs(num).toFixed(0)}`;
              },
            },
          },
        },
      },
      plugins: [overlayPlugin],
    });

    return () => {
      chartRef.current?.destroy();
      chartRef.current = null;
    };
  }, [simResult, dteOffset, opticTheme, colorScheme]);

  return (
    <div className="relative h-full min-h-[270px] w-full bg-rail p-3">
      {!isSimResultRenderable(simResult) ? (
        <div className="flex h-full items-center justify-center text-xs text-ink2">
          {onRetry ? (
            <div className="text-center">
              <p>暂时无法计算盈亏曲线</p>
              <button type="button" onClick={onRetry} className="mt-2 rounded-subtle bg-optic/10 px-3 py-2 text-optic">
                重新计算
              </button>
            </div>
          ) : loading ? "正在计算盈亏曲线…" : "添加合约即可推演组合盈亏"}
        </div>
      ) : (
        <>
          <canvas ref={canvasRef} aria-label="美股期权组合盈亏推演曲线" />
          {loading && <span role="status" className="absolute left-4 top-3 text-xs text-ink2">重新计算中…</span>}
        </>
      )}
    </div>
  );
}

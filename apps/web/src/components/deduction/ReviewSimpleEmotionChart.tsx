"use client";

import { useEffect, useRef } from "react";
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
import type { EmotionCycleBar } from "@/types/terminal";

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

interface ReviewSimpleEmotionChartProps {
  cycle15d: EmotionCycleBar[];
  selectedIso: string;
  onSelectDate: (iso: string) => void;
}

/** Simplified, calm 15-day Market Emotion Chart (ONLY Temperature Line + Limit-Up/Down Bars). */
export function ReviewSimpleEmotionChart({
  cycle15d,
  selectedIso,
  onSelectDate,
}: ReviewSimpleEmotionChartProps) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const chartRef = useRef<Chart | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    chartRef.current?.destroy();
    chartRef.current = null;
    if (cycle15d.length === 0) return;

    const pal = getThemeColors(opticTheme, colorScheme);
    const labels = cycle15d.map((b) => b.mmdd);
    const temps = cycle15d.map((b) => b.temp);
    const zts = cycle15d.map((b) => b.zt_count);
    const dts = cycle15d.map((b) => -Math.abs(b.dt_count));

    chartRef.current = new Chart(canvas, {
      type: "bar",
      data: {
        labels,
        datasets: [
          {
            type: "line",
            label: "市场情绪温度(°)",
            data: temps,
            yAxisID: "yTemp",
            borderColor: pal.optic,
            backgroundColor: pal.opticRgba(0.12),
            fill: true,
            borderWidth: 2.2,
            pointRadius: cycle15d.map((b) => (b.iso === selectedIso ? 5 : 2.5)),
            pointBackgroundColor: cycle15d.map((b) => (b.iso === selectedIso ? pal.gold : pal.optic)),
            tension: 0.25,
          },
          {
            type: "bar",
            label: "涨停家数",
            data: zts,
            yAxisID: "yCnt",
            backgroundColor: cycle15d.map((b) =>
              b.iso === selectedIso ? pal.up : pal.upRgba(0.55)
            ),
            borderRadius: 2,
          },
          {
            type: "bar",
            label: "跌停家数",
            data: dts,
            yAxisID: "yCnt",
            backgroundColor: cycle15d.map((b) =>
              b.iso === selectedIso ? pal.down : pal.downRgba(0.55)
            ),
            borderRadius: 2,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        onClick: (_evt, elements) => {
          const idx = elements[0]?.index;
          if (idx !== undefined && cycle15d[idx]) {
            onSelectDate(cycle15d[idx].iso);
          }
        },
        plugins: {
          legend: {
            position: "top",
            align: "start",
            labels: { color: pal.axisText, boxWidth: 10, font: { size: 10.5 } },
          },
          tooltip: {
            backgroundColor: pal.tooltipBg,
            borderColor: pal.tooltipBorder,
            borderWidth: 1,
            titleColor: pal.tooltipText,
            bodyColor: pal.tooltipBody,
            callbacks: {
              title: (items) => {
                const idx = items[0]?.dataIndex;
                const row = idx !== undefined ? cycle15d[idx] : null;
                return row ? `${row.iso} · ${row.stage_label}期（点击切换复盘日）` : "";
              },
              label: (ctx) => {
                const v = Number(ctx.parsed.y ?? 0);
                if (ctx.dataset.label === "跌停家数") return ` 跌停家数: ${Math.abs(v)} 家`;
                if (ctx.dataset.label === "涨停家数") return ` 涨停家数: ${v} 家`;
                return ` 情绪温度: ${v}°`;
              },
            },
          },
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: { color: pal.axisText, font: { size: 10, family: "'JetBrains Mono', monospace" } },
          },
          yTemp: {
            position: "left",
            min: 0,
            max: 100,
            grid: { color: pal.grid },
            ticks: {
              color: pal.optic,
              stepSize: 25,
              font: { size: 10, family: "'JetBrains Mono', monospace" },
              callback: (v) => `${v}°`,
            },
          },
          yCnt: {
            position: "right",
            grid: { display: false },
            ticks: {
              color: pal.axisText,
              font: { size: 10, family: "'JetBrains Mono', monospace" },
              callback: (v) => `${Math.abs(Number(v))}`,
            },
          },
        },
      },
    });

    return () => {
      chartRef.current?.destroy();
      chartRef.current = null;
    };
  }, [cycle15d, selectedIso, opticTheme, colorScheme, onSelectDate]);

  return (
    <div className="h-[190px] w-full">
      {cycle15d.length === 0 ? (
        <div className="flex h-full items-center justify-center text-xs text-ink2">暂无近 15 日情绪序列</div>
      ) : (
        <canvas ref={canvasRef} className="cursor-pointer" />
      )}
    </div>
  );
}

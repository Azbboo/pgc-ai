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
  type Plugin,
} from "chart.js";
import type { EmotionCycleBar, EmotionStageKey, OpticTheme } from "@/types/terminal";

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

const STAGE_BAND_BG: Record<EmotionStageKey, string> = {
  ice: "rgba(8,153,129,0.16)",
  ebb: "rgba(8,153,129,0.09)",
  diverge: "rgba(56,189,248,0.09)",
  start: "rgba(245,158,11,0.10)",
  ferment: "rgba(242,54,69,0.09)",
  climax: "rgba(242,54,69,0.17)",
};

interface EmotionLifelineChartProps {
  bars: EmotionCycleBar[];
  selectedIso: string;
  opticTheme: OpticTheme;
  onSelectDate: (iso: string) => void;
}

/** One-Chart #3: Multi-Axis Panoramic Emotion Lifeline (Stage Bands + Temperature + Max Board Ladder + ZT/DT Bars + Break Rate). */
export function EmotionLifelineChart({
  bars,
  selectedIso,
  opticTheme,
  onSelectDate,
}: EmotionLifelineChartProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const chartRef = useRef<Chart | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || bars.length === 0) return;
    chartRef.current?.destroy();
    chartRef.current = null;

    const isLight = opticTheme === "daylight";
    const gridCol = isLight ? "rgba(15,23,42,0.06)" : "rgba(148,163,184,0.085)";
    const textCol = isLight ? "#475569" : "#94a3b8";
    const tooltipBg = isLight ? "rgba(255,255,255,0.96)" : "rgba(9,13,22,0.95)";
    const tooltipBorder = isLight ? "rgba(15,23,42,0.14)" : "rgba(148,163,184,0.24)";
    const tooltipTitle = isLight ? "#0f172a" : "#f1f5f9";
    const tooltipBody = isLight ? "#334155" : "#cbd5e1";

    const ctx2d = canvas.getContext("2d");
    const tempGrad = ctx2d
      ? (() => {
          const g = ctx2d.createLinearGradient(0, 0, 0, 185);
          g.addColorStop(0, "rgba(242,54,69,0.28)");
          g.addColorStop(0.7, "rgba(242,54,69,0.05)");
          g.addColorStop(1, "rgba(242,54,69,0.0)");
          return g;
        })()
      : "rgba(242,54,69,0.12)";

    const stageBandPlugin: Plugin = {
      id: "pgcEmotionStageBands",
      beforeDraw(chart) {
        const { ctx, chartArea, scales } = chart;
        if (!chartArea || !scales.x) return;
        const xScale = scales.x;
        ctx.save();
        bars.forEach((b, i) => {
          const xCenter = xScale.getPixelForValue(i);
          const step = bars.length > 1 ? Math.abs(xScale.getPixelForValue(1) - xScale.getPixelForValue(0)) : chartArea.width;
          const xLeft = Math.max(chartArea.left, xCenter - step / 2);
          const xRight = Math.min(chartArea.right, xCenter + step / 2);
          ctx.fillStyle = STAGE_BAND_BG[b.stage_key] || "transparent";
          ctx.fillRect(xLeft, chartArea.top, xRight - xLeft, chartArea.bottom - chartArea.top);
          if (b.iso === selectedIso) {
            ctx.fillStyle = isLight ? "rgba(2,132,199,0.08)" : "rgba(56,189,248,0.11)";
            ctx.fillRect(xLeft, chartArea.top, xRight - xLeft, chartArea.bottom - chartArea.top);
            ctx.strokeStyle = "#38bdf8";
            ctx.lineWidth = 1.4;
            ctx.beginPath();
            ctx.moveTo(xCenter, chartArea.top);
            ctx.lineTo(xCenter, chartArea.bottom);
            ctx.stroke();
            ctx.fillStyle = "#38bdf8";
            ctx.beginPath();
            ctx.arc(xCenter, chartArea.top + 3, 2.5, 0, Math.PI * 2);
            ctx.fill();
          }
        });
        ctx.restore();
      },
    };

    chartRef.current = new Chart(canvas, {
      type: "bar",
      data: {
        labels: bars.map((b) => `${b.mmdd} ${b.stage_label}`),
        datasets: [
          {
            type: "line",
            label: "情绪温度(°)",
            data: bars.map((b) => b.temp),
            yAxisID: "y",
            borderColor: "#f23645",
            backgroundColor: tempGrad,
            fill: true,
            borderWidth: 2.3,
            tension: 0.28,
            pointRadius: bars.map((b) => (b.iso === selectedIso ? 5 : 2.2)),
            pointHoverRadius: 5.5,
            pointBackgroundColor: bars.map((b) => (b.iso === selectedIso ? "#38bdf8" : "#f23645")),
            pointBorderColor: isLight ? "#ffffff" : "#0b111c",
            pointBorderWidth: 1.5,
          },
          {
            type: "line",
            label: "炸板率(%)",
            data: bars.map((b) => b.break_rate),
            yAxisID: "y",
            borderColor: "#c084fc",
            borderWidth: 1.5,
            borderDash: [4, 3],
            tension: 0.2,
            pointRadius: 1.8,
          },
          {
            type: "line",
            label: "最高连板(板)",
            data: bars.map((b) => b.max_board),
            yAxisID: "yBoard",
            borderColor: "#f59e0b",
            borderWidth: 2,
            stepped: true,
            pointRadius: 2.5,
          },
          {
            type: "bar",
            label: "涨停家数",
            data: bars.map((b) => b.zt_count),
            yAxisID: "yCnt",
            backgroundColor: "rgba(242,54,69,0.38)",
            borderRadius: 2,
            barPercentage: 0.45,
          },
          {
            type: "bar",
            label: "跌停家数",
            data: bars.map((b) => -b.dt_count),
            yAxisID: "yCnt",
            backgroundColor: "rgba(8,153,129,0.55)",
            borderRadius: 2,
            barPercentage: 0.45,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        onClick: (_evt, elements) => {
          if (elements.length > 0) {
            const idx = elements[0].index;
            if (bars[idx]) onSelectDate(bars[idx].iso);
          }
        },
        plugins: {
          legend: {
            position: "top",
            align: "start",
            labels: { color: textCol, boxWidth: 10, font: { size: 10 } },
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
            callbacks: {
              label: (ctx) => {
                const v = Number(ctx.parsed.y ?? 0);
                if (ctx.dataset.label === "跌停家数") return ` 跌停家数: ${Math.abs(v)} 家`;
                if (ctx.dataset.label === "涨停家数") return ` 涨停家数: ${v} 家`;
                if (ctx.dataset.label === "最高连板(板)") return ` 最高连板: ${v} 板`;
                if (ctx.dataset.label === "炸板率(%)") return ` 炸板率: ${v.toFixed(1)}%`;
                return ` 情绪温度: ${v}°`;
              },
            },
          },
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: { color: textCol, font: { size: 9.5, family: "'JetBrains Mono', monospace" } },
          },
          y: {
            position: "left",
            min: 0,
            max: 100,
            grid: { color: gridCol },
            ticks: { color: textCol, font: { size: 9.5, family: "'JetBrains Mono', monospace" }, callback: (v) => `${v}°` },
          },
          yBoard: {
            position: "right",
            min: 0,
            suggestedMax: 10,
            grid: { drawOnChartArea: false },
            ticks: { color: "#f59e0b", font: { size: 9.5, family: "'JetBrains Mono', monospace" }, callback: (v) => `${v}板` },
          },
          yCnt: {
            display: false,
            suggestedMin: -60,
            suggestedMax: 320,
          },
        },
      },
      plugins: [stageBandPlugin],
    });

    return () => {
      chartRef.current?.destroy();
      chartRef.current = null;
    };
  }, [bars, selectedIso, opticTheme, onSelectDate]);

  return (
    <div className="panel-card mt-2 p-2.5">
      <div className="mb-1 flex flex-wrap items-center justify-between gap-2 text-[10.5px]">
        <span className="font-bold text-ink1">
          一图看全盘情绪生命线（背景色带 = 冰点/启动/发酵/高潮/分歧/退潮 · 点击任意交易日切换复盘）
        </span>
        <div className="flex items-center gap-2 text-[9.5px] text-ink2">
          <span className="rounded bg-up/15 px-1.5 py-0.5 text-up">红带=发酵/高潮</span>
          <span className="rounded bg-gold/15 px-1.5 py-0.5 text-gold">金带=启动</span>
          <span className="rounded bg-optic/15 px-1.5 py-0.5 text-optic">蓝带=分歧</span>
          <span className="rounded bg-down/15 px-1.5 py-0.5 text-down">绿带=冰点/退潮</span>
        </div>
      </div>
      <div className="relative h-[185px] w-full cursor-pointer">
        <canvas ref={canvasRef} />
      </div>
    </div>
  );
}

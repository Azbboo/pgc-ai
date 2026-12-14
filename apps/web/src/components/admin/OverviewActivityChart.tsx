"use client";

import { useEffect, useRef } from "react";
import {
  ArcElement,
  BarController,
  BarElement,
  CategoryScale,
  Chart,
  DoughnutController,
  Filler,
  Legend,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  Tooltip,
} from "chart.js";
import type { ApiDailyActivityPoint } from "@pgc-ai/api-contract";
import { labelOf, PLAN_LABELS } from "@/components/admin/adminHelpers";
import { safeNum } from "@/lib/formatters";
import { getThemeColors } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";

Chart.register(
  CategoryScale,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  BarController,
  BarElement,
  DoughnutController,
  ArcElement,
  Tooltip,
  Legend,
  Filler
);

interface OverviewActivityChartProps {
  dailyActivity: ApiDailyActivityPoint[];
  planDistribution: Record<string, number>;
}

export function OverviewActivityChart({
  dailyActivity,
  planDistribution,
}: OverviewActivityChartProps) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);

  const activityCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const planCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const activityChartRef = useRef<Pick<Chart, "destroy"> | null>(null);
  const planChartRef = useRef<Pick<Chart, "destroy"> | null>(null);

  useEffect(() => {
    const canvas = activityCanvasRef.current;
    if (!canvas || dailyActivity.length === 0) return;

    activityChartRef.current?.destroy();
    activityChartRef.current = null;

    const pal = getThemeColors(opticTheme, colorScheme);
    const labels = dailyActivity.map((pt) => (pt.date || "").slice(5, 10) || "--");

    activityChartRef.current = new Chart(canvas, {
      type: "line",
      data: {
        labels,
        datasets: [
          {
            label: "日活用户",
            data: dailyActivity.map((p) => safeNum(p.dau, 0)),
            borderColor: pal.optic,
            backgroundColor: pal.opticRgba(0.14),
            borderWidth: 2,
            fill: true,
            pointRadius: 2,
            tension: 0.25,
          },
          {
            label: "周活用户",
            data: dailyActivity.map((p) => safeNum(p.wau, 0)),
            borderColor: pal.gold,
            borderWidth: 1.8,
            pointRadius: 1.5,
            tension: 0.25,
          },
          {
            label: "月活用户",
            data: dailyActivity.map((p) => safeNum(p.mau, 0)),
            borderColor: pal.purple,
            borderWidth: 1.6,
            borderDash: [4, 3],
            pointRadius: 0,
            tension: 0.25,
          },
          {
            label: "每日新增",
            data: dailyActivity.map((p) => safeNum(p.new_users, 0)),
            borderColor: pal.up,
            borderWidth: 1.5,
            pointRadius: 2,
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
          legend: {
            position: "top",
            align: "start",
            labels: { color: pal.axisText, boxWidth: 12, font: { size: 11 } },
          },
          tooltip: {
            backgroundColor: pal.tooltipBg,
            borderColor: pal.tooltipBorder,
            borderWidth: 1,
            titleColor: pal.tooltipText,
            bodyColor: pal.tooltipBody,
          },
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: {
              color: pal.axisText,
              maxTicksLimit: 10,
              font: { size: 10, family: "'JetBrains Mono', monospace" },
            },
          },
          y: {
            beginAtZero: true,
            grid: { color: pal.grid },
            ticks: {
              color: pal.axisText,
              precision: 0,
              font: { size: 10, family: "'JetBrains Mono', monospace" },
            },
          },
        },
      },
    });

    return () => {
      activityChartRef.current?.destroy();
      activityChartRef.current = null;
    };
  }, [dailyActivity, opticTheme, colorScheme]);

  useEffect(() => {
    const canvas = planCanvasRef.current;
    const entries = Object.entries(planDistribution);
    if (!canvas || entries.length === 0) return;

    planChartRef.current?.destroy();
    planChartRef.current = null;

    const pal = getThemeColors(opticTheme, colorScheme);
    const colors = [pal.optic, pal.gold, pal.up, pal.purple, pal.down];

    planChartRef.current = new Chart(canvas, {
      type: "doughnut",
      data: {
        labels: entries.map(([code]) => labelOf(PLAN_LABELS, code, code)),
        datasets: [
          {
            data: entries.map(([, count]) => Math.max(0, safeNum(count, 0))),
            backgroundColor: entries.map((_, idx) => colors[idx % colors.length]),
            borderColor: pal.panelBg,
            borderWidth: 2,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        cutout: "62%",
        plugins: {
          legend: {
            position: "bottom",
            labels: { color: pal.axisText, boxWidth: 12, font: { size: 11 } },
          },
          tooltip: {
            backgroundColor: pal.tooltipBg,
            borderColor: pal.tooltipBorder,
            borderWidth: 1,
            titleColor: pal.tooltipText,
            bodyColor: pal.tooltipBody,
          },
        },
      },
    });

    return () => {
      planChartRef.current?.destroy();
      planChartRef.current = null;
    };
  }, [planDistribution, opticTheme, colorScheme]);

  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
      <section className="panel-card p-4 xl:col-span-8">
        <div className="mb-2 flex items-center justify-between">
          <div>
            <h2 className="text-sm font-bold text-ink1">多周期用户活跃趋势</h2>
            <p className="text-[11px] text-ink2">统计区间内日活、周活、月活与每日新增变化曲线</p>
          </div>
        </div>
        <div className="relative h-64 w-full">
          {dailyActivity.length > 0 ? (
            <canvas ref={activityCanvasRef} />
          ) : (
            <div className="flex h-full items-center justify-center text-xs text-ink2">
              暂无活跃趋势数据
            </div>
          )}
        </div>
      </section>

      <section className="panel-card p-4 xl:col-span-4">
        <div className="mb-2">
          <h2 className="text-sm font-bold text-ink1">会员套餐分布占比</h2>
          <p className="text-[11px] text-ink2">全站有效账号当前所属套餐结构</p>
        </div>
        <div className="relative h-64 w-full">
          {Object.keys(planDistribution).length > 0 ? (
            <canvas ref={planCanvasRef} />
          ) : (
            <div className="flex h-full items-center justify-center text-xs text-ink2">
              暂无套餐分布数据
            </div>
          )}
        </div>
      </section>
    </div>
  );
}

"use client";

import { useEffect, useRef } from "react";
import {
  ArcElement,
  BarController,
  BarElement,
  CategoryScale,
  Chart,
  DoughnutController,
  Legend,
  LinearScale,
  Tooltip,
} from "chart.js";
import type {
  ApiAiUsageDailyPoint,
  ApiAiUsageEngineBreakdown,
  ApiAiUsageRoleBreakdown,
} from "@pgc-ai/api-contract";
import { fmtSafeInt, fmtSafeRate } from "@/components/admin/adminHelpers";
import { safeNum } from "@/lib/formatters";
import { getThemeColors } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";

Chart.register(
  CategoryScale,
  LinearScale,
  BarController,
  BarElement,
  DoughnutController,
  ArcElement,
  Tooltip,
  Legend
);

interface AiUsageChartsProps {
  dailyTrend: ApiAiUsageDailyPoint[];
  byRole: ApiAiUsageRoleBreakdown[];
  byEngine: ApiAiUsageEngineBreakdown[];
}

export function AiUsageCharts({ dailyTrend, byRole, byEngine }: AiUsageChartsProps) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);

  const trendCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const roleCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const trendChartRef = useRef<Pick<Chart, "destroy"> | null>(null);
  const roleChartRef = useRef<Pick<Chart, "destroy"> | null>(null);

  useEffect(() => {
    const canvas = trendCanvasRef.current;
    if (!canvas || dailyTrend.length === 0) return;

    trendChartRef.current?.destroy();
    trendChartRef.current = null;

    const pal = getThemeColors(opticTheme, colorScheme);
    const labels = dailyTrend.map((d) => (d.date || "").slice(5, 10) || "--");

    trendChartRef.current = new Chart(canvas, {
      type: "bar",
      data: {
        labels,
        datasets: [
          {
            label: "正常完成",
            data: dailyTrend.map((d) => safeNum(d.ok, 0)),
            backgroundColor: pal.downRgba(0.75),
            borderRadius: 3,
            stack: "calls",
          },
          {
            label: "限流拦截",
            data: dailyTrend.map((d) => safeNum(d.rate_limited, 0)),
            backgroundColor: pal.goldRgba(0.85),
            borderRadius: 3,
            stack: "calls",
          },
          {
            label: "执行异常",
            data: dailyTrend.map((d) => safeNum(d.error, 0)),
            backgroundColor: pal.upRgba(0.8),
            borderRadius: 3,
            stack: "calls",
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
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
            stacked: true,
            grid: { display: false },
            ticks: {
              color: pal.axisText,
              maxTicksLimit: 10,
              font: { size: 10, family: "'JetBrains Mono', monospace" },
            },
          },
          y: {
            stacked: true,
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
      trendChartRef.current?.destroy();
      trendChartRef.current = null;
    };
  }, [dailyTrend, opticTheme, colorScheme]);

  useEffect(() => {
    const canvas = roleCanvasRef.current;
    if (!canvas || byRole.length === 0) return;

    roleChartRef.current?.destroy();
    roleChartRef.current = null;

    const pal = getThemeColors(opticTheme, colorScheme);
    const palette = [pal.optic, pal.gold, pal.purple, pal.up, pal.down];

    roleChartRef.current = new Chart(canvas, {
      type: "doughnut",
      data: {
        labels: byRole.map((r) => r.label || r.agent_role),
        datasets: [
          {
            data: byRole.map((r) => Math.max(0, safeNum(r.count, 0))),
            backgroundColor: byRole.map((_, idx) => palette[idx % palette.length]),
            borderColor: pal.panelBg,
            borderWidth: 2,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        cutout: "60%",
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
      roleChartRef.current?.destroy();
      roleChartRef.current = null;
    };
  }, [byRole, opticTheme, colorScheme]);

  const totalEngineCount = byEngine.reduce((acc, e) => acc + safeNum(e.count, 0), 0);

  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
      <section className="panel-card p-4 xl:col-span-8">
        <div className="mb-2">
          <h2 className="text-sm font-bold text-ink1">每日智能调用与限流趋势</h2>
          <p className="text-[11px] text-ink2">按日统计正常完成、限流拦截与异常次数堆叠柱状图</p>
        </div>
        <div className="relative h-64 w-full">
          {dailyTrend.length > 0 ? (
            <canvas ref={trendCanvasRef} />
          ) : (
            <div className="flex h-full items-center justify-center text-xs text-ink2">
              统计周期内暂无智能调用记录
            </div>
          )}
        </div>
      </section>

      <section className="panel-card flex flex-col justify-between p-4 xl:col-span-4">
        <div>
          <h2 className="text-sm font-bold text-ink1">副驾驶角色占比</h2>
          <p className="text-[11px] text-ink2">诊股、哨兵、复盘与美股期权助手分布</p>
        </div>
        <div className="relative my-2 h-44 w-full">
          {byRole.length > 0 ? (
            <canvas ref={roleCanvasRef} />
          ) : (
            <div className="flex h-full items-center justify-center text-xs text-ink2">暂无角色占比数据</div>
          )}
        </div>
        <div className="space-y-1.5 border-t border-hairline pt-2.5 text-[11px]">
          {byEngine.map((eng) => (
            <div key={eng.engine_mode} className="flex items-center justify-between">
              <span className="text-ink2">{eng.label || eng.engine_mode}</span>
              <span className="font-mono-num text-ink1">
                {fmtSafeInt(eng.count)} 次 ({fmtSafeRate(eng.count, totalEngineCount)})
              </span>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}

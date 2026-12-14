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
import { getThemeColors } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type {
  AuctionDailyHistoryPoint,
  AuctionSectorHistoryPoint,
  AuctionSparkPoint,
  AuctionTickPoint,
} from "@/types/callAuction";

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

function buildDivider0920Plugin(splitIdx: number, color: string): Plugin {
  return {
    id: "auctionDivider0920",
    afterDatasetsDraw(chart) {
      if (splitIdx < 0) return;
      const xScale = chart.scales.x;
      const area = chart.chartArea;
      if (!xScale || !area) return;
      const xPos = xScale.getPixelForValue(splitIdx);
      const { ctx } = chart;
      ctx.save();
      ctx.beginPath();
      ctx.setLineDash([4, 3]);
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.2;
      ctx.moveTo(xPos, area.top);
      ctx.lineTo(xPos, area.bottom);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = color;
      ctx.font = "600 10px sans-serif";
      ctx.fillText("09:20不可撤", Math.min(xPos + 4, area.right - 64), area.top + 11);
      ctx.restore();
    },
  };
}

export function AuctionIntradayTickChart({ ticks }: { ticks: AuctionTickPoint[] }) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const el = canvasRef.current;
    if (!el || ticks.length === 0) return;
    const pal = getThemeColors(opticTheme, colorScheme);
    const labels = ticks.map((t) => t.time.slice(0, 8));
    const splitIdx = ticks.findIndex((t) => t.time >= "09:20:00");
    const umData = ticks.map((t) =>
      t.um_side === "s" ? -Math.abs(t.unmatched_vol) : t.um_side === "b" ? Math.abs(t.unmatched_vol) : null
    );
    const umColors = ticks.map((t) => (t.um_side === "s" ? pal.downRgba(0.65) : pal.upRgba(0.65)));

    const chart = new Chart(el, {
      type: "bar",
      data: {
        labels,
        datasets: [
          {
            type: "line",
            label: "撮合涨幅(%)",
            data: ticks.map((t) => t.auc_pct_chg),
            yAxisID: "yPct",
            borderColor: pal.optic,
            backgroundColor: pal.opticRgba(0.12),
            borderWidth: 2,
            pointRadius: 0,
            pointHoverRadius: 3.5,
            tension: 0.2,
            fill: true,
            order: 1,
          },
          {
            type: "bar",
            label: "未匹配量(红买/绿卖)",
            data: umData,
            yAxisID: "yVol",
            backgroundColor: umColors,
            barPercentage: 0.75,
            order: 2,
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
            display: true,
            labels: { color: pal.axisText, boxWidth: 10, font: { size: 10 } },
          },
          tooltip: {
            backgroundColor: pal.tooltipBg,
            borderColor: pal.tooltipBorder,
            borderWidth: 1,
            titleColor: pal.tooltipText,
            bodyColor: pal.tooltipBody,
            callbacks: {
              afterBody(items) {
                const idx = items[0]?.dataIndex ?? -1;
                const tk = ticks[idx];
                if (!tk) return [];
                const sideTxt = tk.um_side === "s" ? "卖盘未匹配" : "买盘未匹配";
                return [
                  `撮合价：¥${tk.price.toFixed(2)}`,
                  `已匹配额：${(tk.auc_amt_wan ?? 0).toFixed(0)} 万`,
                  `${sideTxt}：${Math.abs(tk.unmatched_vol).toLocaleString()} 手`,
                ];
              },
            },
          },
        },
        scales: {
          x: {
            ticks: { color: pal.axisText, maxTicksLimit: 7, font: { size: 9.5 } },
            grid: { display: false },
          },
          yPct: {
            position: "left",
            ticks: {
              color: pal.axisText,
              font: { size: 9.5 },
              callback: (v) => `${Number(v).toFixed(1)}%`,
            },
            grid: { color: pal.grid },
          },
          yVol: {
            position: "right",
            ticks: { display: false },
            grid: { display: false },
          },
        },
      },
      plugins: [buildDivider0920Plugin(splitIdx, pal.gold)],
    });
    return () => chart.destroy();
  }, [ticks, opticTheme, colorScheme]);

  if (ticks.length === 0) {
    return (
      <div className="flex h-[170px] items-center justify-center rounded border border-dashed border-hairline text-[11px] text-ink2">
        暂无该日 09:15–09:25 逐笔竞价分时明细
      </div>
    );
  }
  return (
    <div className="h-[170px] w-full">
      <canvas ref={canvasRef} />
    </div>
  );
}

export function AuctionMultiDayHistoryChart({ series }: { series: AuctionDailyHistoryPoint[] }) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const el = canvasRef.current;
    if (!el || series.length === 0) return;
    const pal = getThemeColors(opticTheme, colorScheme);
    const chart = new Chart(el, {
      type: "bar",
      data: {
        labels: series.map((d) => d.mmdd),
        datasets: [
          {
            type: "bar",
            label: "09:25竞价涨(%)",
            data: series.map((d) => d.auc_pct_chg),
            backgroundColor: series.map((d) => (d.auc_pct_chg >= 0 ? pal.upRgba(0.55) : pal.downRgba(0.55))),
            borderRadius: 3,
            barPercentage: 0.6,
            order: 2,
          },
          {
            type: "line",
            label: "相对竞价兑现(%)",
            data: series.map((d) => d.after_auc_pct),
            borderColor: pal.gold,
            backgroundColor: pal.gold,
            borderWidth: 2,
            pointRadius: 3,
            tension: 0.2,
            spanGaps: true,
            order: 1,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { labels: { color: pal.axisText, boxWidth: 10, font: { size: 10 } } },
          tooltip: {
            backgroundColor: pal.tooltipBg,
            borderColor: pal.tooltipBorder,
            borderWidth: 1,
            titleColor: pal.tooltipText,
            bodyColor: pal.tooltipBody,
          },
        },
        scales: {
          x: { ticks: { color: pal.axisText, font: { size: 9.5 } }, grid: { display: false } },
          y: {
            ticks: {
              color: pal.axisText,
              font: { size: 9.5 },
              callback: (v) => `${Number(v).toFixed(1)}%`,
            },
            grid: { color: pal.grid },
          },
        },
      },
    });
    return () => chart.destroy();
  }, [series, opticTheme, colorScheme]);

  if (series.length === 0) {
    return (
      <div className="flex h-[170px] items-center justify-center rounded border border-dashed border-hairline text-[11px] text-ink2">
        暂无近 10 日历史竞价记录
      </div>
    );
  }
  return (
    <div className="h-[170px] w-full">
      <canvas ref={canvasRef} />
    </div>
  );
}

export function AuctionSectorTrendChart({ series }: { series: AuctionSectorHistoryPoint[] }) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const el = canvasRef.current;
    if (!el || series.length === 0) return;
    const pal = getThemeColors(opticTheme, colorScheme);
    const has100 = series.some(
      (d) => typeof d.strength_score === "number" && Number.isFinite(d.strength_score)
    );
    const scoreData = series.map((d) =>
      has100
        ? typeof d.strength_score === "number" && Number.isFinite(d.strength_score)
          ? d.strength_score
          : Math.max(20, Math.min(92, Math.round(32 + Math.max(0, d.sector_score - 10) * 6)))
        : d.sector_score
    );
    const chart = new Chart(el, {
      type: "bar",
      data: {
        labels: series.map((d) => d.mmdd),
        datasets: [
          {
            type: "line",
            label: has100 ? "板块强度分(0~100)" : "竞价强度(10~20分)",
            data: scoreData,
            yAxisID: "yScore",
            borderColor: pal.up,
            backgroundColor: pal.upRgba(0.12),
            borderWidth: 2,
            pointRadius: 3,
            tension: 0.25,
            fill: true,
            order: 1,
          },
          {
            type: "bar",
            label: "相对竞价溢价(%)",
            data: series.map((d) => d.after_auc_premium),
            yAxisID: "yPrem",
            backgroundColor: series.map((d) =>
              (d.after_auc_premium ?? 0) >= 0 ? pal.goldRgba(0.6) : pal.downRgba(0.55)
            ),
            borderRadius: 3,
            barPercentage: 0.55,
            order: 2,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { labels: { color: pal.axisText, boxWidth: 10, font: { size: 10 } } },
          tooltip: {
            backgroundColor: pal.tooltipBg,
            borderColor: pal.tooltipBorder,
            borderWidth: 1,
            titleColor: pal.tooltipText,
            bodyColor: pal.tooltipBody,
          },
        },
        scales: {
          x: { ticks: { color: pal.axisText, font: { size: 9.5 } }, grid: { display: false } },
          yScore: {
            position: "left",
            min: has100 ? 0 : 9,
            max: has100 ? 100 : 21,
            ticks: { color: pal.axisText, font: { size: 9.5 } },
            grid: { color: pal.grid },
          },
          yPrem: {
            position: "right",
            ticks: {
              color: pal.axisText,
              font: { size: 9.5 },
              callback: (v) => `${Number(v).toFixed(1)}%`,
            },
            grid: { display: false },
          },
        },
      },
    });
    return () => chart.destroy();
  }, [series, opticTheme, colorScheme]);

  if (series.length === 0) {
    return (
      <div className="flex h-[150px] items-center justify-center rounded border border-dashed border-hairline text-[11px] text-ink2">
        暂无该题材近 10 日竞价强度序列
      </div>
    );
  }
  return (
    <div className="h-[150px] w-full">
      <canvas ref={canvasRef} />
    </div>
  );
}

export function MiniAuctionSpark({ points }: { points?: AuctionSparkPoint[] }) {
  if (!points || points.length === 0) {
    return <span className="text-[10px] text-ink2/60">--</span>;
  }
  const maxAbs = Math.max(3, ...points.map((p) => Math.abs(p.auc_pct)));
  const w = 56;
  const h = 20;
  const midY = h / 2;
  const slotW = w / Math.max(1, points.length);
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} className="inline-block align-middle">
      <line x1={0} y1={midY} x2={w} y2={midY} stroke="currentColor" strokeOpacity={0.2} strokeWidth={0.8} />
      {points.map((p, idx) => {
        const barH = Math.max(2, (Math.abs(p.auc_pct) / maxAbs) * (midY - 1.5));
        const y = p.auc_pct >= 0 ? midY - barH : midY;
        const x = idx * slotW + 1.5;
        const bw = Math.max(3, slotW - 3);
        const cls = p.auc_pct >= 0 ? "fill-up" : "fill-down";
        return (
          <rect key={p.td + idx} x={x} y={y} width={bw} height={barH} rx={1} className={cls}>
            <title>
              {`${p.td} 竞价 ${p.auc_pct >= 0 ? "+" : ""}${p.auc_pct.toFixed(2)}%${
                p.after_auc_pct != null
                  ? ` · 相对竞价 ${p.after_auc_pct >= 0 ? "+" : ""}${p.after_auc_pct.toFixed(2)}%`
                  : ""
              }`}
            </title>
          </rect>
        );
      })}
    </svg>
  );
}

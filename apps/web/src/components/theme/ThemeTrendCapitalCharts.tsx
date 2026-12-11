"use client";

import { useEffect, useMemo, useRef } from "react";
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
import { Maximize2, Minimize2 } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { SectorHistoryPayload } from "@/lib/sectorResonanceApi";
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
  Tooltip,
  Legend,
  Filler
);

export type ThemeHorizonKey = "intraday" | "5" | "10" | "20" | "60";

const HORIZON_TABS: Array<{ id: ThemeHorizonKey; label: string }> = [
  { id: "intraday", label: "当日分时" },
  { id: "5", label: "近5日" },
  { id: "10", label: "近10日" },
  { id: "20", label: "近20日" },
  { id: "60", label: "近60日" },
];

interface ThemeTrendCapitalChartsProps {
  history: SectorHistoryPayload | null;
  loading: boolean;
  horizon: ThemeHorizonKey;
  expanded: boolean;
  onChangeHorizon: (next: ThemeHorizonKey) => void;
  onToggleExpand: () => void;
}

/** Synced Sector Trend vs Benchmark + Daily Main-Force Net Inflow & Crowding Share Dual Charts. */
export function ThemeTrendCapitalCharts({
  history,
  loading,
  horizon,
  expanded,
  onChangeHorizon,
  onToggleExpand,
}: ThemeTrendCapitalChartsProps) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const trendCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const capitalCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const trendChartRef = useRef<Chart | null>(null);
  const capitalChartRef = useRef<Chart | null>(null);

  const series = useMemo(() => history?.series ?? [], [history?.series]);
  const intraday = useMemo(() => history?.intraday_curve ?? [], [history?.intraday_curve]);
  const isIntraday = horizon === "intraday";
  const lastPt = series[series.length - 1];
  const lastIntra = intraday[intraday.length - 1];

  useEffect(() => {
    const canvas = trendCanvasRef.current;
    if (!canvas) return;
    trendChartRef.current?.destroy();
    trendChartRef.current = null;

    const pal = getThemeColors(opticTheme, colorScheme);
    const hasData = isIntraday ? intraday.length > 0 : series.length > 0;
    if (!hasData) return;

    const labels = isIntraday ? intraday.map((p) => p.time) : series.map((p) => p.mmdd);
    const mainVals = isIntraday ? intraday.map((p) => p.pct_chg) : series.map((p) => p.cum_pct);
    const benchVals = isIntraday ? [] : series.map((p) => p.bench_cum_pct);
    const isPositive = (mainVals[mainVals.length - 1] ?? 0) >= 0;
    const lineColor = isPositive ? pal.up : pal.down;

    const ctx2d = canvas.getContext("2d");
    const areaGrad = ctx2d
      ? (() => {
          const g = ctx2d.createLinearGradient(0, 0, 0, expanded ? 240 : 175);
          g.addColorStop(0, isPositive ? pal.upRgba(0.24) : pal.downRgba(0.22));
          g.addColorStop(1, isPositive ? pal.upRgba(0.01) : pal.downRgba(0.01));
          return g;
        })()
      : pal.upRgba(0.08);

    const datasets: Array<Record<string, unknown>> = [
      {
        label: isIntraday ? `${history?.sector_name || "板块"} 盘中分时(%)` : `${history?.sector_name || "板块"} 累计走势(%)`,
        data: mainVals,
        borderColor: lineColor,
        backgroundColor: areaGrad,
        fill: true,
        borderWidth: 2.2,
        pointRadius: labels.length <= 12 ? 2.5 : 0,
        pointHoverRadius: 4,
        tension: 0.22,
      },
    ];
    if (!isIntraday && benchVals.length > 0) {
      datasets.push({
        label: `${history?.benchmark_name || "沪深300"} 基准(%)`,
        data: benchVals,
        borderColor: pal.optic,
        borderDash: [5, 4],
        borderWidth: 1.5,
        pointRadius: 0,
        pointHoverRadius: 3,
        tension: 0.2,
      });
    }

    trendChartRef.current = new Chart(canvas, {
      type: "line",
      data: { labels, datasets: datasets as never },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: {
            position: "top",
            align: "start",
            labels: { color: pal.axisText, boxWidth: 12, font: { size: 10.5 } },
          },
          tooltip: {
            backgroundColor: pal.tooltipBg,
            borderColor: pal.tooltipBorder,
            borderWidth: 1,
            titleColor: pal.tooltipText,
            bodyColor: pal.tooltipBody,
            callbacks: {
              afterBody: (items) => {
                const idx = items[0]?.dataIndex;
                if (idx === undefined || isIntraday || !series[idx]) return "";
                const pt = series[idx];
                return [
                  `当日涨跌: ${fmtPct(pt.pct_chg)}  超额: ${fmtPct(pt.excess_pct)}`,
                  `红盘率: ${pt.red_ratio_pct.toFixed(0)}%  涨停: ${pt.zt_cnt}家  成交: ${pt.amount_yi.toFixed(0)}亿`,
                ];
              },
            },
          },
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: { color: pal.axisText, maxTicksLimit: 9, font: { size: 9.5, family: "'JetBrains Mono', monospace" } },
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
      trendChartRef.current?.destroy();
      trendChartRef.current = null;
    };
  }, [series, intraday, isIntraday, history?.sector_name, history?.benchmark_name, opticTheme, colorScheme, expanded]);

  useEffect(() => {
    const canvas = capitalCanvasRef.current;
    if (!canvas) return;
    capitalChartRef.current?.destroy();
    capitalChartRef.current = null;

    if (series.length === 0) return;
    const pal = getThemeColors(opticTheme, colorScheme);
    const labels = series.map((p) => p.mmdd);
    const mfVals = series.map((p) => p.mf_net_yi);
    const shareVals = series.map((p) => p.mkt_amt_share_pct);
    const hasMf = mfVals.some((v) => Math.abs(v) > 0.001);
    const barVals = hasMf ? mfVals : series.map((p) => p.amount_yi);

    capitalChartRef.current = new Chart(canvas, {
      type: "bar",
      data: {
        labels,
        datasets: [
          {
            type: "bar",
            label: hasMf ? "每日主力净流入(亿)" : "板块日成交额(亿)",
            data: barVals,
            yAxisID: "y",
            backgroundColor: barVals.map((v, idx) =>
              hasMf
                ? v >= 0
                  ? pal.upRgba(0.75)
                  : pal.downRgba(0.75)
                : (series[idx]?.pct_chg ?? 0) >= 0
                  ? pal.upRgba(0.6)
                  : pal.downRgba(0.6)
            ),
            borderRadius: 2,
          },
          {
            type: "line",
            label: "全市场成交占比(%)",
            data: shareVals,
            yAxisID: "y1",
            borderColor: pal.gold,
            borderWidth: 1.8,
            pointRadius: 0,
            pointHoverRadius: 3,
            tension: 0.25,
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
            labels: { color: pal.axisText, boxWidth: 10, font: { size: 10 } },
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
            ticks: { color: pal.axisText, maxTicksLimit: 9, font: { size: 9.5, family: "'JetBrains Mono', monospace" } },
          },
          y: {
            position: "left",
            grid: { color: pal.grid },
            ticks: {
              color: pal.axisText,
              font: { size: 9.5, family: "'JetBrains Mono', monospace" },
              callback: (v) => `${v}亿`,
            },
          },
          y1: {
            position: "right",
            grid: { display: false },
            ticks: {
              color: pal.gold,
              font: { size: 9.5, family: "'JetBrains Mono', monospace" },
              callback: (v) => `${v}%`,
            },
          },
        },
      },
    });

    return () => {
      capitalChartRef.current?.destroy();
      capitalChartRef.current = null;
    };
  }, [series, opticTheme, colorScheme]);

  return (
    <div className="space-y-2.5">
      {/* Horizon Selector & Expand Toggle */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          <div className="inline-flex items-center rounded-lg border border-hairline bg-subtle p-0.5">
            {HORIZON_TABS.map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => onChangeHorizon(t.id)}
                className={`rounded-md px-2.5 py-1 text-[11px] font-medium transition-colors ${
                  horizon === t.id
                    ? "bg-optic font-semibold text-slate-950"
                    : "text-ink2 hover:text-ink1"
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>

          {!isIntraday && lastPt && (
            <span className="font-mono-num flex items-center gap-2 text-[11px] text-ink2">
              <span>
                区间累计{" "}
                <b className={lastPt.cum_pct >= 0 ? "text-up" : "text-down"}>{fmtPct(lastPt.cum_pct)}</b>
              </span>
              <span>
                相对{history?.benchmark_name || "大盘"}{" "}
                <b className={lastPt.excess_pct >= 0 ? "text-up" : "text-down"}>{fmtPct(lastPt.excess_pct)}</b>
              </span>
            </span>
          )}
          {isIntraday && lastIntra && (
            <span className="font-mono-num text-[11px] text-ink2">
              最新分时 <b className={lastIntra.pct_chg >= 0 ? "text-up" : "text-down"}>{fmtPct(lastIntra.pct_chg)}</b>
              {" · "}强度 <b className="text-gold">{lastIntra.strength.toFixed(0)}</b>
            </span>
          )}
        </div>

        <button
          type="button"
          onClick={onToggleExpand}
          className="inline-flex items-center gap-1 rounded-md border border-hairline bg-subtle px-2.5 py-1 text-[11px] font-medium text-ink2 hover:border-optic/60 hover:text-ink1"
        >
          {expanded ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
          {expanded ? "恢复分栏" : "展开大图"}
        </button>
      </div>

      {/* Main Trend Chart */}
      <div className={`relative w-full rounded-lg border border-hairline/70 bg-subtle/40 p-2 ${expanded ? "h-[248px]" : "h-[188px]"}`}>
        {loading && series.length === 0 ? (
          <div className="flex h-full items-center justify-center text-xs text-ink2">正在载入板块走势曲线...</div>
        ) : isIntraday && intraday.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center gap-1.5 text-center text-xs text-ink2">
            <span>当前板块暂无当日 5 分钟分时明细（休市或标准行业按日线跟踪）</span>
            <button
              type="button"
              onClick={() => onChangeHorizon("20")}
              className="rounded-md bg-optic/15 px-2.5 py-1 text-[11px] font-semibold text-optic hover:bg-optic/25"
            >
              查看近 20 日走势与资金
            </button>
          </div>
        ) : (
          <canvas ref={trendCanvasRef} />
        )}
      </div>

      {/* Synced Capital & Crowding Sub-Chart */}
      <div className={`relative w-full rounded-lg border border-hairline/70 bg-subtle/40 p-2 ${expanded ? "h-[156px]" : "h-[126px]"}`}>
        {series.length === 0 ? (
          <div className="flex h-full items-center justify-center text-xs text-ink2">暂无多日资金流向序列</div>
        ) : (
          <canvas ref={capitalCanvasRef} />
        )}
      </div>
    </div>
  );
}

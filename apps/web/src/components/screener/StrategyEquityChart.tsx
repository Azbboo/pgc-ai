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
import { selectCleanRaceSeries } from "./strategyEvolutionUtils";

interface StrategyEquityChartProps {
  data: StrategyPerformancePayload;
  opticTheme: OpticTheme;
  focusedStrategyId?: string | null;
}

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

type SingleViewMode = "raw_vs_disc" | "daily_bar";

/** Clean Dual-Track 100万 Disciplined Portfolio Equity Chart (Top 3 Race in Overview, 3-Line Focus in Single Strategy). */
export function StrategyEquityChart({
  data,
  opticTheme,
  focusedStrategyId,
}: StrategyEquityChartProps) {
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const [singleMode, setSingleMode] = useState<SingleViewMode>("raw_vs_disc");
  const [showAllRace, setShowAllRace] = useState(false);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const chartRef = useRef<Pick<Chart, "destroy"> | null>(null);

  const isSingleFocus = Boolean(focusedStrategyId);
  const activeStrategyTotal = useMemo(
    () => data.equity_series.filter((s) => s.status === "ACTIVE").length,
    [data.equity_series]
  );

  const timeline = useMemo(() => {
    const dates = Array.from(
      new Set(data.equity_series.flatMap((s) => s.points.map((p) => p.trade_date)))
    ).sort();
    return dates;
  }, [data.equity_series]);

  const focusedSeries = useMemo(() => {
    if (!focusedStrategyId) return null;
    return (
      data.equity_series.find(
        (s) => s.strategy_id === focusedStrategyId && s.status === "ACTIVE"
      ) ??
      data.equity_series.find((s) => s.strategy_id === focusedStrategyId) ??
      null
    );
  }, [data.equity_series, focusedStrategyId]);

  const raceSeries = useMemo(
    () =>
      selectCleanRaceSeries(data.equity_series, data.leaderboard, {
        topN: 3,
        showAll: showAllRace,
      }),
    [data.equity_series, data.leaderboard, showAllRace]
  );

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || timeline.length === 0) return;
    chartRef.current?.destroy();
    chartRef.current = null;

    const pal = getThemeColors(opticTheme, colorScheme);
    const palette = [
      pal.up,
      pal.gold,
      pal.optic,
      pal.purple,
      pal.down,
      pal.upLight,
      "#a78bfa",
      pal.downLight,
    ];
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
          const g = ctx2d.createLinearGradient(0, 0, 0, 240);
          g.addColorStop(0, pal.upRgba(0.22));
          g.addColorStop(0.75, pal.upRgba(0.03));
          g.addColorStop(1, pal.upRgba(0.0));
          return g;
        })()
      : pal.upRgba(0.1);
    const labels = timeline.map((d) => d.slice(5));
    const benchMap = new Map(data.benchmark_curve.map((b) => [b.trade_date, b]));

    if (isSingleFocus && focusedSeries && singleMode === "daily_bar") {
      const pMap = new Map(focusedSeries.points.map((p) => [p.trade_date, p]));
      const vals = timeline.map((td) => pMap.get(td)?.day_signal_pct ?? 0);
      const lbMeta = data.leaderboard.find((r) => r.strategy_id === focusedSeries.strategy_id && r.status === "ACTIVE");
      const barMetricTitle =
        lbMeta?.exit_mode === "split_trail"
          ? "每日精选策略平仓收益(%)"
          : lbMeta?.is_auction_strategy
            ? "每日09:25买入次日兑现(%)"
            : "每日精选次日收盘收益(%)";
      chartRef.current = new Chart(canvas, {
        type: "bar",
        data: {
          labels,
          datasets: [
            {
              label: `${focusedSeries.label} · ${barMetricTitle}`,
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
            legend: { position: "top", align: "start", labels: { color: textCol, boxWidth: 10, font: { size: 10.5 } } },
            tooltip: {
              ...tooltipStyle,
              callbacks: {
                label: (ctx) =>
                  ` ${ctx.dataset.label}: ${Number(ctx.parsed.y ?? 0) >= 0 ? "+" : ""}${Number(ctx.parsed.y ?? 0).toFixed(2)}%`,
              },
            },
          },
          scales: {
            x: {
              grid: { display: false },
              ticks: { color: textCol, maxTicksLimit: 10, font: { size: 9.5, family: "'JetBrains Mono', monospace" } },
            },
            y: {
              grid: { color: gridCol },
              ticks: {
                color: textCol,
                font: { size: 9.5, family: "'JetBrains Mono', monospace" },
                callback: (v) => `${v}%`,
              },
            },
          },
        },
      });
    } else if (isSingleFocus && focusedSeries) {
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
              label: `${focusedSeries.label} · 情绪控仓版(%)`,
              data: discArr,
              borderColor: pal.up,
              backgroundColor: discGrad,
              borderWidth: 2.3,
              fill: true,
              pointRadius: 0,
              pointHoverRadius: 4.5,
              tension: 0.25,
            },
            {
              label: `${focusedSeries.label} · 无风控满仓版(%)`,
              data: rawArr,
              borderColor: pal.gold,
              borderWidth: 1.7,
              borderDash: [4, 3],
              pointRadius: 0,
              pointHoverRadius: 4,
              tension: 0.24,
            },
            {
              label: "上证基准(%)",
              data: shArr,
              borderColor: pal.isLight ? "#64748b" : "#94a3b8",
              borderWidth: 1.3,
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
            legend: { position: "top", align: "start", labels: { color: textCol, boxWidth: 10, font: { size: 10.5 } } },
            tooltip: {
              ...tooltipStyle,
              callbacks: {
                label: (ctx) =>
                  ` ${ctx.dataset.label}: ${Number(ctx.parsed.y ?? 0) >= 0 ? "+" : ""}${Number(ctx.parsed.y ?? 0).toFixed(2)}%`,
              },
            },
          },
          scales: {
            x: {
              grid: { display: false },
              ticks: { color: textCol, maxTicksLimit: 10, font: { size: 9.5, family: "'JetBrains Mono', monospace" } },
            },
            y: {
              grid: { color: gridCol },
              ticks: {
                color: textCol,
                font: { size: 9.5, family: "'JetBrains Mono', monospace" },
                callback: (v) => `${v}%`,
              },
            },
          },
        },
      });
    } else {
      const datasets = raceSeries.map((ser, idx) => {
        const pMap = new Map(ser.points.map((p) => [p.trade_date, p]));
        let lastVal = 0;
        const vals = timeline.map((td) => {
          const hit = pMap.get(td);
          if (hit) lastVal = hit.disc_return_pct;
          return lastVal;
        });
        const isShadow = ser.status === "SHADOW";
        return {
          label: isShadow ? `${ser.label} (影子)` : ser.label,
          data: vals,
          borderColor: palette[idx % palette.length],
          borderWidth: idx === 0 && !isShadow ? 2.4 : isShadow ? 1.7 : 1.8,
          borderDash: isShadow ? [5, 3] : [],
          pointRadius: 0,
          pointHoverRadius: 4,
          tension: 0.25,
        };
      });

      const portfolio = new Map(data.global_portfolio?.equity_curve?.flatMap((point) =>
        point.trade_date && point.nav != null && Number.isFinite(point.nav)
          ? [[point.trade_date, (point.nav - 1) * 100] as const] : []
      ));
      if (portfolio.size && timeline.every((td) => portfolio.has(td))) {
        datasets.unshift({
          label: "主战全局风控组合",
          data: timeline.map((td) => portfolio.get(td)!),
          borderColor: pal.purple,
          borderWidth: 2.5,
          borderDash: [7, 2],
          pointRadius: 0,
          pointHoverRadius: 4,
          tension: 0,
        });
      }
      let lastSh = 0;
      const shVals = timeline.map((td) => {
        const bp = benchMap.get(td);
        if (bp) lastSh = bp.sh_return_pct;
        return lastSh;
      });
      datasets.push({
        label: "上证基准",
        data: shVals,
        borderColor: pal.isLight ? "#64748b" : "#94a3b8",
        borderWidth: 1.3,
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
            legend: { position: "top", align: "start", labels: { color: textCol, boxWidth: 10, font: { size: 10.5 } } },
            tooltip: {
              ...tooltipStyle,
              callbacks: {
                label: (ctx) =>
                  ` ${ctx.dataset.label}: ${Number(ctx.parsed.y ?? 0) >= 0 ? "+" : ""}${Number(ctx.parsed.y ?? 0).toFixed(2)}%`,
              },
            },
          },
          scales: {
            x: {
              grid: { display: false },
              ticks: { color: textCol, maxTicksLimit: 10, font: { size: 9.5, family: "'JetBrains Mono', monospace" } },
            },
            y: {
              grid: { color: gridCol },
              ticks: {
                color: textCol,
                font: { size: 9.5, family: "'JetBrains Mono', monospace" },
                callback: (v) => `${v}%`,
              },
            },
          },
        },
      });
    }

    return () => {
      chartRef.current?.destroy();
      chartRef.current = null;
    };
  }, [data, timeline, isSingleFocus, focusedSeries, singleMode, raceSeries, opticTheme, colorScheme]);

  return (
    <div className="panel-card flex flex-col p-3">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="text-xs font-bold text-ink1">
            {isSingleFocus && focusedSeries
              ? `${focusedSeries.label} · 100万模拟仓净值曲线`
              : showAllRace
                ? `全策略（${activeStrategyTotal}套）净值赛马`
                : "前三名策略净值对照（100万情绪控仓模拟仓）"}
          </div>
          <div className="font-mono-num tabular-nums text-[10px] text-ink2">
            区间 {data.start_date || "—"} 至 {data.end_date || "—"} · 近 {data.window_days} 个交易日
            {data.global_portfolio && !isSingleFocus && "（全局组合买卖各收千分之一点五）"}
          </div>
        </div>

        {isSingleFocus ? (
          <div className="flex items-center gap-0.5 rounded-md bg-subtle p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => setSingleMode("raw_vs_disc")}
              className={`rounded px-2 py-0.5 font-medium ${
                singleMode === "raw_vs_disc" ? "bg-panel font-semibold text-ink1" : "text-ink2 hover:text-ink1"
              }`}
            >
              控仓 vs 满仓
            </button>
            <button
              type="button"
              onClick={() => setSingleMode("daily_bar")}
              className={`rounded px-2 py-0.5 font-medium ${
                singleMode === "daily_bar" ? "bg-panel font-semibold text-ink1" : "text-ink2 hover:text-ink1"
              }`}
            >
              每日收益柱
            </button>
          </div>
        ) : activeStrategyTotal > 3 ? (
          <div className="flex items-center gap-0.5 rounded-md bg-subtle p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => setShowAllRace(false)}
              className={`rounded px-2 py-0.5 font-medium ${
                !showAllRace ? "bg-panel font-semibold text-ink1" : "text-ink2 hover:text-ink1"
              }`}
            >
              领跑 Top 3
            </button>
            <button
              type="button"
              onClick={() => setShowAllRace(true)}
              className={`rounded px-2 py-0.5 font-medium ${
                showAllRace ? "bg-panel font-semibold text-ink1" : "text-ink2 hover:text-ink1"
              }`}
            >
              全部 {activeStrategyTotal} 套
            </button>
          </div>
        ) : null}
      </div>

      <div className="relative h-[220px] w-full sm:h-[250px]">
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

"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useEffect, useRef } from "react";
import {
  BarController,
  BarElement,
  CategoryScale,
  Chart,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  Tooltip,
  type ChartDataset,
} from "chart.js";
import { useSheetField } from "@/hooks/useSheetField";
import { getThemeColors } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { EmotionCycleBar } from "@/types/terminal";
import { modes, reviewDescription, reviewSeries, type ReviewMode } from "./reviewSeries";
import css from "./ReviewPulse.module.css";

Chart.register(
  CategoryScale,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  BarController,
  BarElement,
  Tooltip
);

type Props = {
  cycle15d: EmotionCycleBar[];
  selectedIso: string;
  onSelectDate: (iso: string) => void;
};

const ticks = { size: 10, family: "'JetBrains Mono', monospace" };

/** Each day retains its own x position even if one of the series is unavailable. */
export function ReviewSimpleEmotionChart({ cycle15d: rows, selectedIso, onSelectDate }: Props) {
  const theme = useTerminalStore((s) => s.opticTheme);
  const scheme = useTerminalStore((s) => s.colorScheme);
  const [mode, change] = useSheetField<ReviewMode>("review/cycle-mode", "breadth");
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const select = useRef(onSelectDate);
  useEffect(() => {
    select.current = onSelectDate;
  }, [onSelectDate]);
  const series = reviewSeries(rows, mode);
  const count = rows.length;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !rows.length) return;
    const pal = getThemeColors(theme, scheme);
    const whole = reviewSeries(rows, mode);
    const first = rows.findIndex(
      (r, i) =>
        whole.up[i] != null || whole.down?.[i] != null || whole.temp[i] != null || r.iso === selectedIso
    );
    const visible = rows.slice(Math.max(0, first));
    const { temp, days, up, down, positive, negative } = reviewSeries(visible, mode);
    const amount = mode === "amount";
    const datasets: ChartDataset<"bar" | "line", (number | null)[]>[] = [];
    if (days)
      datasets.push({
        type: "line",
        label: "情绪温度",
        data: temp,
        yAxisID: "yTemp",
        borderColor: pal.optic,
        borderWidth: 2.2,
        pointHoverRadius: 5,
        pointRadius: visible.map((row) => (row.iso === selectedIso ? 4.5 : 2.5)),
        pointBackgroundColor: visible.map((row) => (row.iso === selectedIso ? pal.gold : pal.optic)),
        cubicInterpolationMode: "monotone",
        spanGaps: false,
      });
    const bars = (label: string, data: (number | null)[], color: (opacity: number) => string) => {
      datasets.push({
        type: "bar",
        label,
        data,
        yAxisID: "yCount",
        grouped: false,
        maxBarThickness: 28,
        backgroundColor: visible.map((row) => color(row.iso === selectedIso ? 0.95 : 0.52)),
        borderRadius: 4,
        barPercentage: 0.85,
        categoryPercentage: 0.85,
      });
    };
    bars(positive, up, amount ? pal.goldRgba : pal.upRgba);
    if (down) bars(negative, down, pal.downRgba);
    const chart = new Chart(canvas, {
      type: "bar",
      data: { labels: visible.map((b) => b.mmdd), datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        onClick: (event, _elements, graph) => {
          if (event.x == null || event.y == null) return;
          const { left, right, top, bottom } = graph.chartArea;
          if (event.x < left || event.x > right || event.y < top || event.y > bottom) return;
          const i = graph.scales.x.getValueForPixel(event.x);
          if (i != null && visible[i]) select.current(visible[i].iso);
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: pal.tooltipBg,
            borderColor: pal.tooltipBorder,
            borderWidth: 1,
            titleColor: pal.tooltipText,
            bodyColor: pal.tooltipBody,
            bodyFont: ticks,
            callbacks: {
              title: (items) => {
                const row = visible[items[0]?.dataIndex];
                return row
                  ? row.iso + (row.temp != null && row.stage_label ? " · " + row.stage_label + "期" : "")
                  : "";
              },
              label: (item) => {
                const value = item.parsed.y;
                const unit = item.dataset.type === "line" ? "°" : amount ? " 亿" : " 家";
                return " " + item.dataset.label + "  " + (value == null ? "待补" : Math.abs(value) + unit);
              },
            },
          },
        },
        scales: {
          x: {
            grid: { display: false },
            border: { display: false },
            ticks: {
              color: pal.axisText,
              font: ticks,
              maxRotation: 0,
              maxTicksLimit: 8,
              autoSkipPadding: 12,
            },
          },
          yTemp: {
            display: !!days,
            position: "left",
            min: 0,
            max: 100,
            grid: { display: false },
            border: { display: false },
            ticks: { color: pal.axisText, font: ticks, stepSize: 25, callback: (v) => v + "°" },
          },
          yCount: {
            position: "right",
            beginAtZero: true,
            bounds: "data",
            grid: { color: (ctx) => (ctx.tick.value === 0 ? pal.zeroLine : pal.grid) },
            border: { display: false },
            ticks: {
              color: pal.axisText,
              font: ticks,
              maxTicksLimit: 6,
              precision: 0,
              callback: (v) => Math.abs(Number(v)) + (amount ? "亿" : ""),
            },
          },
        },
      },
    });
    return () => {
      chart.destroy();
    };
  }, [rows, selectedIso, theme, scheme, mode]);

  return (
    <div className={"panel-card " + css.series}>
      <div className={css.seriesHead}>
        <div role="group" aria-label="复盘图指标">
          {(Object.keys(modes) as ReviewMode[]).map((key) => (
            <button key={key} type="button" onClick={() => change(key)} aria-pressed={mode === key}>
              {modes[key]}
            </button>
          ))}
        </div>
        {count > 0 && (
          <label>
            <PrecisionSelect
              aria-label="从趋势图选择复盘日期"
              value={selectedIso}
              onChange={onSelectDate}
              options={[
                ...(!rows.some((r) => r.iso === selectedIso) ? [[selectedIso, selectedIso] as const] : []),
                ...reviewDescription(rows, mode).map((text, i) => ({
                  value: rows[i].iso, label: rows[i].iso, hint: text.slice(rows[i].iso.length).trim(),
                })),
              ]}
            />
          </label>
        )}
      </div>
      {series.empty ? (
        <p className="m-auto py-10 text-xs text-ink2">暂无可核对的走势，可切换指标或日期。</p>
      ) : (
        <>
          <div className={css.graph}>
            <canvas
              ref={canvasRef}
              aria-label={modes[mode] + "与情绪温度，可从日期列表查看各日数值"}
              role="img"
            />
          </div>
          <div className={css.chartKey}>
            <span>
              <i style={{ background: series.down ? "var(--up)" : "var(--gold)" }} />
              {series.positive}
            </span>
            {series.down && (
              <span>
                <i style={{ background: "var(--down)" }} />
                {series.negative}
              </span>
            )}
            {series.coverage < count && (
              <span className="font-mono-num">
                {series.coverage}/{count} 日齐全
              </span>
            )}
            <span>
              <i className={css.line} />
              情绪温度{" "}
              <b className="font-mono-num">
                {series.days}/{count}
              </b>{" "}
              日
            </span>
          </div>
        </>
      )}
    </div>
  );
}

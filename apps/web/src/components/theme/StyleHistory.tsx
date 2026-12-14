"use client";

import type { ApiMarketStyle } from "@pgc-ai/api-contract";
import { CategoryScale, Chart, LinearScale, LineController, LineElement, PointElement } from "chart.js";
import { useEffect, useRef } from "react";
import { fmtPct } from "@/lib/formatters";
import { getThemeColors } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { readings } from "./styleModel";
import css from "./StyleDrawer.module.css";

Chart.register(CategoryScale, LinearScale, LineController, LineElement, PointElement);

type Props = { data: ApiMarketStyle; active: number; choose: (i: number) => void };

export function StyleHistory({ data, active, choose }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const dates = useRef<HTMLDivElement>(null);
  const theme = useTerminalStore((s) => s.opticTheme);
  const scheme = useTerminalStore((s) => s.colorScheme);
  const labels = data.days;

  useEffect(() => {
    const el = canvas.current;
    if (!el || !labels.length) return;
    const p = getThemeColors(theme, scheme);
    const values = data.points.map((d) => d && readings(d));
    const curve = (label: string, color: string, points: (number | null)[]) => ({
      label,
      data: points,
      borderColor: color,
      backgroundColor: color,
      borderWidth: 2,
      pointRadius: 2,
      pointBorderColor: p.panelBg,
    });
    const chart = new Chart(el, {
      type: "line",
      data: {
        labels,
        datasets: [
          {
            ...curve(
              "站上 20 日线",
              p.gold,
              values.map((r) => r?.trend ?? null)
            ),
            borderDash: [6, 3],
          },
          curve(
            "红盘占比",
            p.optic,
            values.map((r) => r?.broad ?? null)
          ),
          {
            label: "半数",
            data: labels.map(() => 50),
            pointRadius: 0,
            borderColor: p.axisText,
            borderDash: [2, 5],
            borderWidth: 1,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        events: [],
        spanGaps: false,
        layout: { padding: { top: 6, bottom: 6 }, autoPadding: false },
        scales: { x: { display: false, offset: true }, y: { display: false, min: 0, max: 100 } },
        plugins: { legend: { display: false }, tooltip: { enabled: false } },
      },
    });
    return () => chart.destroy();
  }, [data.points, labels, theme, scheme]);

  useEffect(() => {
    const element = dates.current?.querySelector("button[aria-pressed='true']");
    if (element && dates.current) {
      const pane = dates.current,
        r = element.getBoundingClientRect(),
        rect = pane.getBoundingClientRect();
      if (r.left < rect.left) pane.scrollLeft += r.left - rect.left;
      if (r.right > rect.right) pane.scrollLeft += r.right - rect.right;
    }
  }, [active]);

  return (
    <div className={css.timeline} ref={dates}>
      <div>
        <div className={css.chart}>
          <canvas ref={canvas} aria-hidden />
        </div>
        <div className={css.dates} role="group" aria-label="选择风格对照日期">
          {labels.map((day, i) => {
            const point = data.points[i],
              info = point && readings(point);
            const description = info
              ? "红盘 " +
                fmtPct(info.broad, 1, false) +
                "，站上 20 日线 " +
                (info.trend == null ? "缺样本" : fmtPct(info.trend, 1, false))
              : "当日缺行情";
            return (
              <button
                key={day}
                type="button"
                aria-label={day + " " + description}
                title={day + " · " + description}
                aria-pressed={active === i}
                data-gap={!info}
                onClick={() => choose(i)}
                onKeyDown={(e) => {
                  const next =
                    e.key === "ArrowLeft"
                      ? i - 1
                      : e.key === "ArrowRight"
                        ? i + 1
                        : e.key === "Home"
                          ? 0
                          : e.key === "End"
                            ? labels.length - 1
                            : null;
                  if (next === null) return;
                  e.preventDefault();
                  if (next < 0 || next >= labels.length) return;
                  choose(next);
                  dates.current?.querySelectorAll("button")[next]?.focus({ preventScroll: true });
                }}
              >
                <span>{day.slice(5, 7)}/</span>
                {day.slice(-2)}
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}

"use client";

import { useEffect, useRef, useState } from "react";
import {
  CategoryScale,
  Chart,
  Legend,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  Tooltip,
} from "chart.js";
import { HorizonTabs, type ThemeHorizonKey } from "./HorizonTabs";
import { SectorMinutes } from "./SectorMinutes";
import { RotationTable } from "./RotationTable";
import { fmtPct } from "@/lib/formatters";
import type { MainlinesComparePayload } from "@/lib/sectorResonanceApi";
import { getThemeColors } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";

Chart.register(CategoryScale, LinearScale, LineController, LineElement, PointElement, Tooltip, Legend);

interface ThemeMainlineCompareChartProps {
  data: MainlinesComparePayload | null;
  loading: boolean;
  horizon: ThemeHorizonKey;
  stamp: string;
  selectedCode: string;
  onChangeHorizon: (value: ThemeHorizonKey) => void;
  onSelectSector: (code: string) => void;
  onOpenDay: (day: string, code: string, at?: string) => void;
}

/** Synchronized Multi-Mainline Rotation Comparison Chart (dynamic Top 5~6 market mainlines). */
export function ThemeMainlineCompareChart({
  data,
  loading,
  horizon,
  stamp,
  selectedCode,
  onChangeHorizon,
  onSelectSector,
  onOpenDay,
}: ThemeMainlineCompareChartProps) {
  const [panel, setPanel] = useState("走势");
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const chartRef = useRef<Pick<Chart, "destroy"> | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    chartRef.current?.destroy();
    chartRef.current = null;
    if (!data || data.mainlines.length === 0) return;

    const pal = getThemeColors(opticTheme, colorScheme);
    const datasets = [
      ...data.mainlines.map((m) => ({
        label: m.sector_name,
        data: m.cum_series,
        borderColor: m.color,
        borderWidth: m.sector_code === selectedCode ? 3 : 1.9,
        pointRadius: 0,
        pointHoverRadius: 4,
        tension: 0.22,
      })),
      ...(data.has_benchmark === false
        ? []
        : [
            {
              label: `${data.benchmark_name}(基准)`,
              data: data.benchmark_series,
              borderColor: pal.axisText,
              borderDash: [5, 4],
              borderWidth: 1.3,
              pointRadius: 0,
              tension: 0.2,
            },
          ]),
    ];

    chartRef.current = new Chart(canvas, {
      type: "line",
      data: { labels: data.mmdd_labels, datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: pal.tooltipBg,
            borderColor: pal.tooltipBorder,
            borderWidth: 1,
            titleColor: pal.tooltipText,
            bodyColor: pal.tooltipBody,
            callbacks: {
              label: (ctx) =>
                ` ${ctx.dataset.label}: ${Number(ctx.parsed.y ?? 0) >= 0 ? "+" : ""}${Number(ctx.parsed.y ?? 0).toFixed(2)}%`,
            },
          },
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: {
              color: pal.axisText,
              maxTicksLimit: 10,
              font: { size: 9.5, family: "'JetBrains Mono', monospace" },
            },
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
      chartRef.current?.destroy();
      chartRef.current = null;
    };
  }, [data, selectedCode, opticTheme, colorScheme, panel, horizon]);

  return (
    <section aria-label="板块轮动对比" className="p-2 sm:p-3">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-1 rounded-subtle border border-hairline bg-rail p-1" role="group" aria-label="板块对比方式">
          {["走势", "强弱矩阵", "轮动线索"].map((key) => (
            <button
              type="button"
              key={key}
              aria-pressed={panel === key}
              className="min-h-8 rounded-subtle px-2 text-xs text-ink2 aria-pressed:bg-panel aria-pressed:text-optic"
              onClick={() => setPanel(key)}
            >
              {key}
            </button>
          ))}
        </div>
        <HorizonTabs value={horizon} onChange={onChangeHorizon} label="多板块对比周期" />
      </div>

      {horizon === "intraday" ? (
        data ? (
          <SectorMinutes
            data={data}
            selected={selectedCode}
            stamp={stamp}
            panel={panel}
            jump={onSelectSector}
            open={(time, code) => onOpenDay(data.trade_date, code, time)}
          />
        ) : (
          <p role="status" className="p-4 text-xs text-ink2">
            {loading ? "正在核对分时…" : "当天分时读取失败"}
          </p>
        )
      ) : (
        <>
          {data && data.mmdd_labels.length > 0 && data.mmdd_labels.length < Number(horizon) && (
            <p className="font-mono-num mb-2 text-[11px] text-gold">
              实际 {data.mmdd_labels.length} / {horizon} 日 · 仅对比已收录的交易日
            </p>
          )}
          {data && data.mainlines.length > 0 && (
            <div className="mb-2 flex items-center gap-1.5 overflow-x-auto">
              {data.mainlines.map((m) => {
                const active = m.sector_code === selectedCode;
                return (
                  <button
                    key={m.sector_code}
                    type="button"
                    aria-pressed={active}
                    onClick={() => onSelectSector(m.sector_code)}
                    className={`inline-flex shrink-0 items-center gap-1.5 rounded-subtle border border-hairline px-2.5 py-1.5 text-xs transition-colors ${
                      active
                        ? "bg-optic/15 font-semibold text-ink1"
                        : "bg-subtle/70 text-ink2 hover:bg-subtle hover:text-ink1"
                    }`}
                  >
                    <span
                      className="inline-block h-2 w-2 rounded-full"
                      style={{ backgroundColor: m.color }}
                    />
                    <span>{m.sector_name}</span>
                    <span
                      className={`font-mono-num font-bold ${m.cum_window_pct == null ? "text-ink2" : m.cum_window_pct >= 0 ? "text-up" : "text-down"}`}
                    >
                      {m.cum_window_pct == null ? "样本不足" : fmtPct(m.cum_window_pct)}
                    </span>
                  </button>
                );
              })}
            </div>
          )}

          {panel !== "走势" && data ? (
            <RotationTable data={data} matrix={panel === "强弱矩阵"} openDay={onOpenDay} />
          ) : (
            <div className="h-[195px] w-full">
              {loading && !data ? (
                <div className="flex h-full items-center justify-center text-xs text-ink2">
                  正在生成多主线轮动走势...
                </div>
              ) : data?.mainlines.length ? (
                <canvas aria-label="主线轮动对比" ref={canvasRef} />
              ) : (
                <div role="status" className="flex h-full items-center justify-center text-xs text-ink2">
                  暂无对比数据，请切换周期或刷新题材行情。
                </div>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}

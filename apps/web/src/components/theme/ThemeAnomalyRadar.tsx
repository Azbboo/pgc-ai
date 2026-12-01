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
import { AlertTriangle, Flame, Radio, ShieldBan, Zap } from "lucide-react";
import { api } from "@/lib/api";
import { fmtPct } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { FlashFilter, ThemeWorkspacePayload } from "@/types/terminal";
import { ThemeRotationHeatmap } from "./ThemeRotationHeatmap";

Chart.register(CategoryScale, LinearScale, LineController, LineElement, PointElement, Tooltip, Legend);

const FILTER_TABS: Array<{ id: FlashFilter; label: string }> = [
  { id: "ALL", label: "全部" },
  { id: "IGNITE", label: "早盘点火" },
  { id: "BLEED", label: "资金抽血" },
  { id: "LAGGARD", label: "午后跟风" },
];

const KIND_TAG: Record<string, { label: string; cls: string }> = {
  IGNITE: { label: "早盘点火", cls: "bg-up/15 text-up" },
  BLEED: { label: "资金抽血", cls: "bg-purpleWarn/15 text-purpleWarn" },
  LAGGARD: { label: "午后跟风", cls: "bg-down/15 text-down" },
  ROTATION: { label: "常态轮动", cls: "bg-subtle text-ink2" },
};

export function ThemeAnomalyRadar() {
  const rollingDays = useTerminalStore((s) => s.rollingDays);
  const dayIdx = useTerminalStore((s) => s.dayIdx);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const flashFilter = useTerminalStore((s) => s.flashFilter);
  const setFlashFilter = useTerminalStore((s) => s.setFlashFilter);
  const activeThemeId = useTerminalStore((s) => s.activeThemeId);
  const setActiveThemeId = useTerminalStore((s) => s.setActiveThemeId);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const liveFlashes = useTerminalStore((s) => s.liveFlashes);

  const [payload, setPayload] = useState<ThemeWorkspacePayload | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const chartRef = useRef<Chart | null>(null);

  const tradeDate = rollingDays[dayIdx]?.iso || "2026-11-27";

  useEffect(() => {
    let active = true;
    api
      .themeAnomalies(tradeDate, flashFilter)
      .then((res) => active && setPayload(res))
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [tradeDate, flashFilter]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !payload) return;

    chartRef.current?.destroy();
    const isLight = opticTheme === "daylight";
    const gridColor = isLight ? "rgba(15,23,42,0.06)" : "rgba(148,163,184,0.08)";
    const textColor = isLight ? "#475569" : "#94a3b8";
    const palette: Record<string, string> = {
      CHIP: "#f23645",
      HUAWEI: "#f59e0b",
      CPO: "#38bdf8",
      META_EBB: "#c084fc",
    };

    const chart = new Chart(canvas, {
      type: "line",
      data: {
        labels: payload.intraday_series.minutes,
        datasets: payload.intraday_series.camps.map((c) => ({
          label: c.theme_name,
          data: c.points,
          borderColor: palette[c.theme_id] || "#94a3b8",
          backgroundColor: "transparent",
          borderWidth: c.theme_id === "META_EBB" ? 2.5 : 2,
          borderDash: c.theme_id === "META_EBB" ? [5, 4] : undefined,
          pointRadius: 0,
          tension: 0.25,
        })),
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: { legend: { labels: { color: textColor, boxWidth: 10, font: { size: 11 } } } },
        scales: {
          x: { grid: { display: false }, ticks: { color: textColor, font: { size: 10, family: "JetBrains Mono" } } },
          y: {
            grid: { color: gridColor },
            ticks: { color: textColor, font: { size: 10, family: "JetBrains Mono" }, callback: (v) => `${v}%` },
          },
        },
      },
    });
    chartRef.current = chart;
    return () => {
      chart.destroy();
      chartRef.current = null;
    };
  }, [payload, opticTheme]);

  const activeTheme =
    payload?.themes_anatomy.find((t) => t.theme_id === activeThemeId) ?? payload?.themes_anatomy[0];

  const mergedEvents = [
    ...liveFlashes.filter((f) => flashFilter === "ALL" || f.anomaly_kind === flashFilter).slice(0, 3),
    ...(payload?.flash_events ?? []),
  ];

  return (
    <div className="mx-auto max-w-[1680px] space-y-3 p-3">
      {/* Compact 1-Line Summary Bar (No bulky report KPI cards) */}
      <section className="panel-card flex flex-wrap items-center justify-between gap-3 px-4 py-2 text-xs">
        <div className="flex flex-wrap items-center gap-4">
          <span className="flex items-center gap-1.5 text-ink2">
            <Zap className="h-3.5 w-3.5 text-up" />
            早盘点火 <b className="font-mono-num text-up">{payload?.summary_kpis.ignite_count ?? 0}</b>
          </span>
          <span className="flex items-center gap-1.5 text-ink2">
            <AlertTriangle className="h-3.5 w-3.5 text-purpleWarn" />
            抽血警报 <b className="font-mono-num text-purpleWarn">{payload?.summary_kpis.bleed_count ?? 0}</b>
          </span>
          <span className="flex items-center gap-1.5 text-ink2">
            <ShieldBan className="h-3.5 w-3.5 text-down" />
            午后跟风 <b className="font-mono-num text-down">{payload?.summary_kpis.laggard_count ?? 0}</b>
          </span>
          <span className="flex items-center gap-1.5 text-ink2">
            <Flame className="h-3.5 w-3.5 text-gold" />
            主力净流入第一 <b className="text-ink1">{payload?.summary_kpis.top_inflow_theme ?? "--"}</b>
            <b className="font-mono-num text-up">+{payload?.summary_kpis.top_inflow_yi.toFixed(1) ?? "0.0"}亿</b>
          </span>
        </div>
        <span className="font-mono-num text-[11px] text-ink2">交易日 {tradeDate}</span>
      </section>

      {/* Seesaw Chart (7) + Flash Wire (5) */}
      <section className="grid grid-cols-1 gap-3 lg:grid-cols-12">
        <div className="panel-card p-3.5 lg:col-span-7">
          <div className="mb-2 flex items-center justify-between text-xs font-semibold text-ink1">
            <span>盘中主力板块与退潮阵营分时强弱对比</span>
            <span className="font-mono-num text-[11px] font-normal text-ink2">09:25—15:00</span>
          </div>
          <div className="h-64 w-full">
            <canvas ref={canvasRef} />
          </div>
        </div>

        <div className="panel-card flex flex-col p-3.5 lg:col-span-5">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 text-xs font-semibold text-ink1">
              <Radio className="h-3.5 w-3.5 text-up" />
              盘中板块异动快讯
            </span>
            <div className="flex gap-1">
              {FILTER_TABS.map((tb) => (
                <button
                  key={tb.id}
                  type="button"
                  onClick={() => setFlashFilter(tb.id)}
                  className={`rounded px-2 py-0.5 text-[11px] ${
                    flashFilter === tb.id ? "bg-optic text-slate-950 font-semibold" : "bg-subtle text-ink2"
                  }`}
                >
                  {tb.label}
                </button>
              ))}
            </div>
          </div>

          <div className="h-64 space-y-1.5 overflow-y-auto pr-1">
            {mergedEvents.map((ev) => {
              const badge = KIND_TAG[ev.anomaly_kind] || KIND_TAG.ROTATION;
              return (
                <div
                  key={ev.event_id}
                  onClick={() => ev.igniter_symbol && selectStock(ev.igniter_symbol, true)}
                  className="subtle-card cursor-pointer px-2.5 py-2 transition-colors hover:border-optic/50"
                >
                  <div className="flex items-center justify-between text-[11px]">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono-num text-ink2">{ev.event_time}</span>
                      <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${badge.cls}`}>
                        {badge.label}
                      </span>
                      <span className="font-semibold text-ink1">{ev.sector_name}</span>
                    </div>
                    <span className={`font-mono-num font-bold ${ev.sector_gain_pct >= 0 ? "text-up" : "text-down"}`}>
                      {fmtPct(ev.sector_gain_pct)}
                    </span>
                  </div>
                  <div className="mt-1 text-xs text-ink1">{ev.headline}</div>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* Six Themes Front-Runner vs Laggard Breakdown */}
      <section className="panel-card p-3.5">
        <div className="mb-2.5 flex items-center justify-between">
          <span className="text-xs font-semibold text-ink1">主线题材前排真核 vs 跟风后排（点击股票直达 K 线主图）</span>
        </div>

        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
          {(payload?.themes_anatomy ?? []).map((th) => {
            const active = activeTheme?.theme_id === th.theme_id;
            return (
              <button
                key={th.theme_id}
                type="button"
                onClick={() => setActiveThemeId(th.theme_id)}
                className={`rounded-lg border p-2 text-left transition-colors ${
                  active ? "border-optic bg-optic/10" : "border-hairline bg-subtle hover:border-optic/40"
                }`}
              >
                <div className="flex items-center justify-between text-xs">
                  <span className="truncate font-semibold text-ink1">{th.theme_name}</span>
                  <span className={`font-mono-num font-bold ${th.sector_gain_pct >= 0 ? "text-up" : "text-down"}`}>
                    {fmtPct(th.sector_gain_pct)}
                  </span>
                </div>
                <div className="font-mono-num mt-0.5 text-[10px] text-ink2">
                  {th.zt_count} · {th.net_inflow_yi >= 0 ? "+" : ""}
                  {th.net_inflow_yi.toFixed(0)}亿
                </div>
              </button>
            );
          })}
        </div>

        {activeTheme && (
          <div className="mt-3 grid grid-cols-1 gap-3 lg:grid-cols-3">
            <div className="subtle-card p-3 text-xs">
              <div className="font-semibold text-gold">板块买点与联动铁律</div>
              <p className="mt-1.5 leading-relaxed text-ink2">{activeTheme.catalyst_note}</p>
              <p className="mt-2 rounded border border-gold/30 bg-gold/8 p-2 leading-relaxed text-ink1">
                {activeTheme.dip_linkage_rule}
              </p>
            </div>

            <div className="subtle-card p-3 text-xs">
              <div className="font-semibold text-up">早盘先手前排核心（回踩关注）</div>
              <div className="mt-2 space-y-1.5">
                {activeTheme.igniters.length === 0 ? (
                  <div className="rounded bg-purpleWarn/10 p-2.5 text-purpleWarn">
                    当前板块处于退潮抽血期，无先手核心，严禁抄底。
                  </div>
                ) : (
                  [...activeTheme.igniters, ...activeTheme.assists].map((st) => (
                    <button
                      key={st.symbol}
                      type="button"
                      onClick={() => selectStock(st.symbol, true)}
                      className="flex w-full items-center justify-between rounded border border-hairline bg-panel px-2.5 py-1.5 text-left hover:border-up/60"
                    >
                      <div>
                        <span className="font-semibold text-ink1">{st.name}</span>
                        <span className="font-mono-num ml-1.5 text-[10px] text-ink2">{st.symbol.split(".")[0]}</span>
                        <div className="text-[10px] text-ink2">{st.role}</div>
                      </div>
                      <span className="font-mono-num font-bold text-up">{st.pct}</span>
                    </button>
                  ))
                )}
              </div>
            </div>

            <div className="subtle-card p-3 text-xs">
              <div className="font-semibold text-down">午后被动后排（高潮忌追）</div>
              <div className="mt-2 space-y-1.5">
                {activeTheme.laggards.map((st) => (
                  <button
                    key={st.symbol}
                    type="button"
                    onClick={() => selectStock(st.symbol, true)}
                    className="flex w-full items-center justify-between rounded border border-down/30 bg-panel px-2.5 py-1.5 text-left hover:border-down"
                  >
                    <div>
                      <span className="font-semibold text-ink1">{st.name}</span>
                      <span className="font-mono-num ml-1.5 text-[10px] text-ink2">{st.symbol.split(".")[0]}</span>
                      <div className="text-[10px] text-ink2">{st.role}</div>
                    </div>
                    <span className="font-mono-num font-semibold text-down">{st.pct}</span>
                  </button>
                ))}
              </div>
            </div>
          </div>
        )}
      </section>

      {payload && (
        <ThemeRotationHeatmap
          dates={payload.rotation_dates}
          matrix={payload.rotation_20d}
          activeTradeDate={tradeDate}
        />
      )}
    </div>
  );
}

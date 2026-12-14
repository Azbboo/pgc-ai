"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { CategoryScale, Chart, LinearScale, LineController, LineElement, PointElement, Tooltip } from "chart.js";
import { Activity, ChevronDown } from "lucide-react";
import { fmtPct, safeDiv, safeNum } from "@/lib/formatters";
import { getThemeColors } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type {
  StrategyEquityPoint, StrategyHistorySummary, StrategyLeaderboardRow, StrategyPerformancePayload,
} from "@/types/terminal";
import css from "./SignalScorecard.module.css";

Chart.register(CategoryScale, LinearScale, LineController, LineElement, PointElement, Tooltip);

type Props = {
  performance?: StrategyPerformancePayload;
  summary?: StrategyHistorySummary;
  strategy: string;
  focus: (id: string) => void;
  date: string;
  selectDate: (iso: string) => void;
};
type Score = StrategyLeaderboardRow & { sample_count?: number };
const count = (s: Score) => safeNum(s.sample_count ?? s.verified_picks);
const rate = (n?: number) => Number.isFinite(n) ? fmtPct(n, 1, false) : "—";
const tone = (n?: number) => !n ? "" : n > 0 ? css.up : css.down;

function Gauge({ value }: { value?: number }) {
  return <span className={css.track} aria-hidden><i style={{ width: Math.min(100, Math.max(0, safeNum(value))) + "%" }} /></span>;
}

function Instruments({ summary, active }: { summary?: StrategyHistorySummary; active: number }) {
  const verified = safeNum(summary?.verified);
  const loss = verified > 0 && summary && Number.isFinite(summary.noodles)
    ? 100 * safeDiv(summary.noodles, verified) : undefined;
  return (
    <dl className={"panel-card xl:col-span-4 " + css.kpis}>
      <div className={css.blue}>
        <dt>综合胜率</dt>
        <dd>{verified ? rate(summary?.win_rate) : "—"}</dd>
        <Gauge value={verified ? summary?.win_rate : 0} />
      </div>
      <div className={verified ? tone(summary?.avg_primary_pct) : ""}>
        <dt>策略主均益</dt>
        <dd>{verified ? fmtPct(summary?.avg_primary_pct) : "—"}</dd>
        <small>次日收盘均益 <b>{verified ? fmtPct(summary?.avg_close_pct) : "—"}</b></small>
      </div>
      <div>
        <dt>核验信号数</dt>
        <dd>{summary ? verified : "—"} <small>/ {summary ? safeNum(summary.total) : "—"}</small></dd>
        <small>生效策略 <b>{active}</b> 个</small>
      </div>
      <div className={css.amber}>
        <dt>大面风控率</dt>
        <dd>{rate(loss)}</dd>
        <small>已标记大面 <b>{summary ? safeNum(summary.noodles) : "—"}</b> 笔</small>
      </div>
    </dl>
  );
}

function linesFor(performance: StrategyPerformancePayload | undefined, strategy: string) {
  const active = (performance?.equity_series ?? []).filter((s) => s.status === "ACTIVE" && s.points?.length);
  const order = (performance?.leaderboard ?? []).filter((s) => s.status === "ACTIVE").map((s) => s.strategy_id);
  const series = strategy ? active.filter((s) => s.strategy_id === strategy).slice(0, 1)
    : active.sort((a, b) => order.indexOf(a.strategy_id) - order.indexOf(b.strategy_id)).slice(0, 3);
  const benchmark = performance?.benchmark_curve ?? [];
  const dates = Array.from(new Set([...series.flatMap((s) => s.points), ...benchmark].map((p) => p.trade_date))).sort();
  function align(points: StrategyEquityPoint[], metric: "disc_return_pct" | "sh_return_pct") {
    const map = new Map(points.map((p) => [p.trade_date, p[metric]]));
    return dates.map((date) => {
      const n = map.get(date);
      return n != null && Number.isFinite(n) ? n : null;
    });
  }
  const lines = series.map((s) => ({ label: s.label, data: align(s.points, "disc_return_pct"), dashed: false }));
  if (benchmark.length) lines.push({ label: "上证基准", data: align(benchmark, "sh_return_pct"), dashed: true });
  return { lines, dates, hasStrategy: !!series.length };
}

function EquityCurve({ performance, strategy, date, selectDate }: Omit<Props, "focus">) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const optic = useTerminalStore((s) => s.opticTheme);
  const scheme = useTerminalStore((s) => s.colorScheme);
  const { dates, lines, hasStrategy } = useMemo(() => linesFor(performance, strategy), [performance, strategy]);
  const palette = useMemo(() => getThemeColors(optic, scheme), [optic, scheme]);
  const colors = useMemo(() => [palette.optic, palette.up, palette.gold], [palette]);
  useEffect(() => {
    if (!canvas.current || !dates.length) return;
    const mono = getComputedStyle(canvas.current).getPropertyValue("--font-mono").trim();
    const font = { family: mono || '"JetBrains Mono", monospace', size: 10 };
    const chart = new Chart(canvas.current, {
      type: "line",
      data: {
        labels: dates,
        datasets: lines.map(({ label, data, dashed }, i) => {
          const color = dashed ? palette.ink2 : colors[i];
          return {
            label, data, borderColor: color, backgroundColor: color, borderWidth: dashed ? 1.5 : 2,
            borderDash: dashed ? [5, 4] : [], pointHoverRadius: 4, pointHitRadius: 8,
            pointRadius: dates.map((d) => d === date || dates.length === 1 ? 3 : 0),
          };
        }),
      },
      options: {
        responsive: true, maintainAspectRatio: false, animation: false,
        interaction: { mode: "index", intersect: false, axis: "x" },
        onClick: (_, hits) => {
          if (hits.length) selectDate(dates[hits[0].index]);
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: palette.tooltipBg, titleColor: palette.tooltipText, bodyColor: palette.tooltipBody,
            borderColor: palette.tooltipBorder, borderWidth: 1, bodyFont: font, titleFont: font,
            callbacks: { label: (item) => item.dataset.label + "  " + fmtPct(item.parsed.y) },
          },
        },
        scales: {
          x: { grid: { display: false }, ticks: {
            color: palette.ink2, font, maxTicksLimit: 8, maxRotation: 0,
            callback: (_, i) => dates[i]?.slice(5),
          } },
          y: { grid: { color: palette.grid }, ticks: {
            color: palette.ink2, font, maxTicksLimit: 5, callback: (n) => n + "%",
          } },
        },
      },
    });
    return () => chart.destroy();
  }, [dates, lines, palette, colors, date, selectDate]);

  return (
    <section className={"panel-card min-w-0 xl:col-span-8 " + css.curve}>
      <header className={css.heading}>
        <h3><Activity size={15} />累计收益与上证基准</h3>
        <span>点选曲线筛选信号日</span>
      </header>
      <div className={css.legend}>
        {lines.map((line, i) => (
          <span key={i}><i style={{ borderColor: line.dashed ? palette.ink2 : colors[i],
            borderTopStyle: line.dashed ? "dashed" : "solid" }} />{line.label}</span>
        ))}
      </div>
      <div className={css.plot}>
        {dates.length ? (
          <canvas ref={canvas} tabIndex={0} aria-label="累计收益，按左右键选择信号日" onKeyDown={(event) => {
            if (!["ArrowRight", "ArrowLeft"].includes(event.key)) return;
            event.preventDefault();
            const i = dates.indexOf(date);
            const step = event.key === "ArrowLeft" ? -1 : 1;
            selectDate(dates[i < 0 ? (step < 0 ? dates.length - 1 : 0) : Math.min(dates.length - 1, Math.max(0, i + step))]);
          }} />
        ) : <p className={css.notice}>{performance ? "窗口内暂无可绘制的收益记录" : "等待收益记录"}</p>}
      </div>
      {!hasStrategy && !!dates.length && <small>当前策略暂无收益曲线，仅显示基准。</small>}
    </section>
  );
}

export function SignalScorecardDeck({ performance, summary, strategy, focus, date, selectDate }: Props) {
  const [expanded, expand] = useState(false);
  const active = (performance?.leaderboard ?? []).filter((row) => row.status === "ACTIVE")
    .sort((a, b) => Number(count(b) > 0) - Number(count(a) > 0));
  const selected = active.find((s) => s.strategy_id === strategy);
  const shown = expanded ? active : active.slice(0, 5);
  if (selected && !shown.includes(selected)) shown.splice(4, 1, selected);
  return (
    <>
      <header className={css.heading}>
        <h3><span className={css.badge}>策略兑现账单</span>{selected?.strategy_name ?? "全部策略"}</h3>
        <span>事后核验{performance?.start_date && <time> · {performance.start_date} 至 {performance.end_date}</time>}</span>
      </header>
      <div className="grid grid-cols-1 gap-3 xl:grid-cols-12">
        <Instruments summary={summary} active={strategy ? Number(!!selected) : active.length} />
        <EquityCurve performance={performance} strategy={strategy} date={date} selectDate={selectDate} />
      </div>
      <section aria-label="策略对比">
        <header className={css.heading}>
          <h3>策略对比 <small>按窗口统计</small></h3>
          <button className={css.reset} aria-pressed={!strategy} onClick={() => focus("")}>全部策略</button>
          {active.length > 5 && (
            <button aria-expanded={expanded} className="ml-auto" onClick={() => expand(!expanded)}>
              {expanded ? "收起" : "展开全部 " + active.length + " 个"}<ChevronDown size={14} />
            </button>
          )}
        </header>
        <div className="mt-2 grid grid-cols-2 gap-2.5 md:grid-cols-3 xl:grid-cols-5">
          {shown.map((row) => {
            const n = count(row);
            const swing = row.strategy_track === "TREND_ROTATION" || row.exit_mode === "split_trail";
            return (
              <button key={row.strategy_id} aria-pressed={strategy === row.strategy_id}
                aria-label={"筛选策略 " + row.strategy_name} title={row.strategy_name}
                className={["panel-card", css.strategy, n ? tone(row.avg_close_pct) : ""].join(" ")}
                onClick={() => focus(strategy === row.strategy_id ? "" : row.strategy_id)}>
                <span><strong className="truncate">{row.short_name || row.strategy_name}</strong>
                  <small>{swing ? "波段跟踪" : "次日兑现"}</small></span>
                <span>胜率 <b>{n ? rate(row.win_rate) : "—"}</b></span>
                <Gauge value={n ? row.win_rate : 0} />
                <span>均益 <b>{n ? fmtPct(row.avg_close_pct) : "—"}</b></span>
                <small>{n} 笔 · 大面 {n ? rate(row.big_noodle_rate) : "—"}</small>
              </button>
            );
          })}
        </div>
      </section>
    </>
  );
}

"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Chart,
  Filler,
  Legend,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  CategoryScale,
  Tooltip,
} from "chart.js";
import {
  ArrowDown,
  ArrowLeft,
  ArrowUp,
  ArrowUpDown,
  Compass,
  Flame,
  FolderPlus,
  LineChart,
  Newspaper,
  Radio,
  RefreshCw,
  Search,
  Zap,
} from "lucide-react";
import { ChartSkeleton, TableRowsSkeleton } from "@/components/shared/SkeletonLoader";
import { api } from "@/lib/api";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { ThemeRadarBoardPayload, ThemeRadarDetailPayload, WorkstationView } from "@/types/terminal";
import { ThemeQuadrantChart } from "./ThemeQuadrantChart";

const VIEW_LABELS: Record<WorkstationView, string> = {
  watch: "实盘看盘",
  screener: "选股入池",
  theme: "题材异动",
  echelon: "连板梯队",
  review: "盘后复盘",
};

Chart.register(LineController, LineElement, PointElement, LinearScale, CategoryScale, Tooltip, Legend, Filler);

type SortKey = "strength" | "pct_chg" | "chg_speed" | "main_net";

const SORT_OPTIONS: Array<{ id: SortKey; label: string }> = [
  { id: "strength", label: "强度" },
  { id: "pct_chg", label: "涨幅" },
  { id: "chg_speed", label: "5分涨速" },
  { id: "main_net", label: "主力净额" },
];

const CURVE_COLORS = ["#f23645", "#38bdf8", "#f59e0b"];

function roleBadgeStyle(role: string) {
  if (role === "前排领涨") return "bg-up/15 text-up border-up/40";
  if (role === "容量中军") return "bg-optic/15 text-optic border-optic/40";
  if (role === "强势助攻") return "bg-gold/15 text-gold border-gold/40";
  if (role === "炸板警示" || role === "午后跟风") return "bg-purpleWarn/15 text-purpleWarn border-purpleWarn/40";
  return "bg-subtle text-ink2 border-hairline";
}

/** Redesigned v4.0 Locked 3-Pane Real-Time Theme Wind-Mouth Monitor (Zero Report Clutter). */
export function ThemeRadarWorkstation() {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const accessToken = useTerminalStore((s) => s.accessToken);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const openDualCompare = useTerminalStore((s) => s.openDualCompare);
  const openDrillModal = useTerminalStore((s) => s.openDrillModal);
  const previousView = useTerminalStore((s) => s.previousView);
  const returnToPreviousView = useTerminalStore((s) => s.returnToPreviousView);
  const targetThemeQuery = useTerminalStore((s) => s.targetThemeQuery);
  const consumeTargetThemeQuery = useTerminalStore((s) => s.consumeTargetThemeQuery);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const setSopFields = useTerminalStore((s) => s.setSopFields);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [sortBy, setSortBy] = useState<SortKey>("strength");
  const [searchQ, setSearchQ] = useState("");
  const [board, setBoard] = useState<ThemeRadarBoardPayload | null>(null);
  const [selectedSym, setSelectedSym] = useState<string>("");
  const [detail, setDetail] = useState<ThemeRadarDetailPayload | null>(null);
  const [centerChartMode, setCenterChartMode] = useState<"quadrant" | "intraday">("quadrant");
  const [rightTab, setRightTab] = useState<"timeline" | "leaders" | "catalysts">("timeline");
  const [loadingBoard, setLoadingBoard] = useState(false);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [cSortCol, setCSortCol] = useState<"default" | "pctChg" | "amountYi" | "boards">("default");
  const [cSortAsc, setCSortAsc] = useState(false);

  const toggleCSort = (col: "pctChg" | "amountYi" | "boards") => {
    if (cSortCol === col) {
      setCSortAsc((prev) => !prev);
    } else {
      setCSortCol(col);
      setCSortAsc(false);
    }
  };

  const sortedConstituents = useMemo(() => {
    const raw = detail?.constituents ?? [];
    if (cSortCol === "default") return raw;
    const copy = [...raw];
    copy.sort((a, b) => {
      const va = a[cSortCol] ?? 0;
      const vb = b[cSortCol] ?? 0;
      return cSortAsc ? va - vb : vb - va;
    });
    return copy;
  }, [detail?.constituents, cSortCol, cSortAsc]);

  // Cross-view jump: auto-filter & lock onto jumped theme sector from 盘后复盘
  useEffect(() => {
    if (!targetThemeQuery) return;
    setSearchQ(targetThemeQuery);
    setSelectedSym("");
    consumeTargetThemeQuery();
  }, [targetThemeQuery, consumeTargetThemeQuery]);

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const chartInstRef = useRef<Chart | null>(null);

  const loadBoard = useCallback(() => {
    setLoadingBoard(true);
    api
      .themeRadarBoard(sortBy, searchQ)
      .then((res) => {
        setBoard(res);
        setSelectedSym((prev) => {
          if (prev && res.themes.some((t) => t.theme_symbol === prev)) return prev;
          return res.themes[0]?.theme_symbol || "";
        });
      })
      .catch(() => {})
      .finally(() => setLoadingBoard(false));
  }, [sortBy, searchQ]);

  useEffect(() => {
    const t = window.setTimeout(loadBoard, searchQ ? 120 : 0);
    return () => window.clearTimeout(t);
  }, [loadBoard, searchQ]);

  useEffect(() => {
    if (!selectedSym) return;
    let alive = true;
    setLoadingDetail(true);
    api
      .themeRadarDetail(selectedSym)
      .then((res) => alive && setDetail(res))
      .catch(() => {})
      .finally(() => alive && setLoadingDetail(false));
    return () => {
      alive = false;
    };
  }, [selectedSym]);

  // Render real 5-minute intraday comparison chart
  useEffect(() => {
    const canvas = canvasRef.current;
    if (centerChartMode !== "intraday" || !canvas || !detail) return;
    if (chartInstRef.current) {
      chartInstRef.current.destroy();
      chartInstRef.current = null;
    }
    const mins = detail.intraday.minutes;
    const curves = detail.intraday.curves;
    if (mins.length === 0 || curves.length === 0) return;

    const isLight = opticTheme === "daylight";
    const gridCol = isLight ? "rgba(15,23,42,0.06)" : "rgba(148,163,184,0.08)";
    const txtCol = isLight ? "#475569" : "#94a3b8";
    const ctx2d = canvas.getContext("2d");
    const primaryGrad = ctx2d
      ? (() => {
          const g = ctx2d.createLinearGradient(0, 0, 0, 210);
          g.addColorStop(0, "rgba(242,54,69,0.24)");
          g.addColorStop(1, "rgba(242,54,69,0.0)");
          return g;
        })()
      : "rgba(242,54,69,0.08)";

    chartInstRef.current = new Chart(canvas, {
      type: "line",
      data: {
        labels: mins,
        datasets: curves.map((c, idx) => ({
          label: c.theme_name,
          data: c.points,
          borderColor: CURVE_COLORS[idx % CURVE_COLORS.length],
          backgroundColor: idx === 0 ? primaryGrad : "transparent",
          borderWidth: idx === 0 ? 2.4 : 1.5,
          borderDash: idx === 0 ? [] : [4, 3],
          pointRadius: 0,
          pointHoverRadius: 4,
          tension: 0.26,
          fill: idx === 0,
        })),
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
            labels: { color: txtCol, boxWidth: 12, font: { size: 11 } },
          },
          tooltip: {
            backgroundColor: isLight ? "rgba(255,255,255,0.96)" : "rgba(9,13,22,0.95)",
            borderColor: isLight ? "rgba(15,23,42,0.14)" : "rgba(148,163,184,0.24)",
            borderWidth: 1,
            titleColor: isLight ? "#0f172a" : "#f1f5f9",
            bodyColor: isLight ? "#334155" : "#cbd5e1",
            padding: 10,
            cornerRadius: 8,
            boxPadding: 4,
            usePointStyle: true,
            titleFont: { size: 11, weight: "bold" },
            bodyFont: { size: 10.5, family: "'JetBrains Mono', monospace" },
            callbacks: {
              label: (ctx) => ` ${ctx.dataset.label}: ${Number(ctx.parsed.y ?? 0).toFixed(2)}%`,
            },
          },
        },
        scales: {
          x: {
            ticks: { color: txtCol, maxTicksLimit: 8, font: { size: 10, family: "'JetBrains Mono', monospace" } },
            grid: { color: gridCol },
          },
          y: {
            ticks: {
              color: txtCol,
              font: { size: 10, family: "'JetBrains Mono', monospace" },
              callback: (v) => `${Number(v) >= 0 ? "+" : ""}${Number(v).toFixed(1)}%`,
            },
            grid: { color: gridCol },
          },
        },
      },
    });

    return () => {
      if (chartInstRef.current) {
        chartInstRef.current.destroy();
        chartInstRef.current = null;
      }
    };
  }, [detail, opticTheme, centerChartMode]);

  const handleQuickPool = async (symbol: string, name: string) => {
    try {
      const updated = await api.addResearchPool(accessToken, [symbol], `题材风口·${detail?.theme_name || "主线"}`);
      setResearchPool(updated);
      const clean = symbol.toUpperCase();
      if (!sopPicks.includes(clean)) {
        setSopFields({ sopPicks: [...sopPicks, clean] });
      }
      pushToast({ title: `已加入「明日作战池」并完成 AI 评级：${name}`, tone: "success" });
    } catch (err) {
      pushToast({ title: "入池失败", description: String(err), tone: "danger" });
    }
  };

  const summary = board?.market_summary;
  const maxStrength = Math.max(1, ...(board?.themes.map((t) => t.strength) ?? [1]));

  return (
    <div className="flex flex-col bg-app lg:h-[calc(100vh-44px)] lg:overflow-hidden">
      {/* Top Compact Market Wind-Mouth Strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-panel px-4 py-2 text-xs">
        <div className="flex flex-wrap items-center gap-3">
          {previousView && previousView !== "theme" && (
            <button
              type="button"
              onClick={returnToPreviousView}
              className="flex items-center gap-1 rounded-md border border-optic/50 bg-optic/15 px-2 py-0.5 text-[11px] font-bold text-optic transition-colors hover:bg-optic hover:text-slate-950"
            >
              <ArrowLeft className="h-3 w-3" />
              返回{VIEW_LABELS[previousView]}
            </button>
          )}
          <span className="flex items-center gap-1.5 font-bold text-ink1">
            <Flame className="h-4 w-4 text-up" />
            全市场题材风口实盘监控
          </span>
          {board?.trade_date && (
            <span className="font-mono-num text-[11px] text-ink2">{board.trade_date}</span>
          )}
          {summary && (
            <div className="font-mono-num flex flex-wrap items-center gap-3 border-l border-hairline pl-3 text-[11px]">
              <span className="text-ink2">
                涨停 <b className="text-up">{summary.zt_count}</b> 家
              </span>
              <span className="text-ink2">
                炸板率 <b className="text-gold">{summary.break_rate.toFixed(1)}%</b>
              </span>
              <span className="text-ink2">
                跌停 <b className="text-down">{summary.dt_count}</b> 家
              </span>
              <span className="text-ink2">
                连板高度 <b className="text-up">{summary.max_board}板</b>
              </span>
              {summary.top3_themes.length > 0 && (
                <span className="hidden items-center gap-1 text-ink2 xl:flex">
                  最强主线：
                  {summary.top3_themes.map((nm) => (
                    <span key={nm} className="rounded bg-up/15 px-1.5 py-0.5 text-[10px] font-semibold text-up">
                      {nm}
                    </span>
                  ))}
                </span>
              )}
            </div>
          )}
        </div>

        <button
          type="button"
          onClick={loadBoard}
          disabled={loadingBoard}
          className="flex items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 hover:border-optic/60"
        >
          <RefreshCw className={`h-3 w-3 ${loadingBoard ? "animate-spin" : ""}`} />
          刷新风口
        </button>
      </div>

      {/* Main Locked 3-Pane Split */}
      <div className="flex min-h-0 flex-1 flex-col lg:flex-row lg:overflow-hidden">
        {/* LEFT PANE: Sortable Real Themes List */}
        <aside className="flex w-full shrink-0 flex-col border-b border-hairline bg-rail lg:w-[295px] lg:border-b-0 lg:border-r">
          <div className="space-y-2 border-b border-hairline p-2.5">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink2" />
              <input
                value={searchQ}
                onChange={(e) => setSearchQ(e.target.value)}
                placeholder="筛选题材名称..."
                className="h-7 w-full rounded border border-hairline bg-panel pl-8 pr-2 text-xs text-ink1 outline-none focus:border-optic"
              />
            </div>
            <div className="grid grid-cols-4 gap-1 rounded bg-subtle p-0.5 text-[11px]">
              {SORT_OPTIONS.map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => setSortBy(opt.id)}
                  className={`rounded py-1 font-medium transition-colors ${
                    sortBy === opt.id ? "bg-panel text-ink1 font-semibold" : "text-ink2 hover:text-ink1"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <div className="max-h-72 flex-1 divide-y divide-hairline overflow-y-auto lg:max-h-none">
            {(board?.themes ?? []).map((t, idx) => {
              const active = t.theme_symbol === selectedSym;
              const barPct = Math.min(100, Math.round((t.strength / maxStrength) * 100));
              return (
                <button
                  key={t.theme_symbol}
                  type="button"
                  onClick={() => setSelectedSym(t.theme_symbol)}
                  className={`flex w-full flex-col gap-1 px-3 py-2 text-left transition-colors ${
                    active ? "bg-optic/10 border-l-2 border-l-optic" : "hover:bg-subtle/70"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-1.5">
                      <span
                        className={`font-mono-num flex h-4 w-4 shrink-0 items-center justify-center rounded text-[10px] font-bold ${
                          idx < 3 ? "bg-up/20 text-up" : "bg-subtle text-ink2"
                        }`}
                      >
                        {idx + 1}
                      </span>
                      <span className="truncate text-xs font-semibold text-ink1">{t.theme_name}</span>
                    </div>
                    <span className={`font-mono-num shrink-0 text-xs font-bold ${t.pct_chg >= 0 ? "text-up" : "text-down"}`}>
                      {fmtPct(t.pct_chg)}
                    </span>
                  </div>

                  <div className="font-mono-num flex items-center justify-between text-[10px] text-ink2">
                    <div className="flex items-center gap-1.5">
                      {t.zt_count > 0 && (
                        <span className="rounded bg-up/15 px-1 text-up">{t.zt_count}涨停</span>
                      )}
                      <span>净流 {t.main_net_yi >= 0 ? "+" : ""}{t.main_net_yi.toFixed(1)}亿</span>
                    </div>
                    <span>涨速 {t.chg_speed >= 0 ? "+" : ""}{t.chg_speed.toFixed(2)}</span>
                  </div>

                  <div className="h-1 w-full overflow-hidden rounded-full bg-subtle">
                    <div
                      className={`h-full rounded-full ${t.pct_chg >= 0 ? "bg-up/75" : "bg-down/75"}`}
                      style={{ width: `${barPct}%` }}
                    />
                  </div>
                </button>
              );
            })}
          </div>
        </aside>

        {/* CENTER PANE: Selected Theme 5-Min Intraday Curve + Real Constituent Stocks */}
        <section className="flex min-w-0 flex-1 flex-col overflow-hidden">
          {/* Upper: Toggleable Theme Quadrant Star Map (One-Chart #2) <-> 5-Min Intraday Curve */}
          <div className="flex h-[288px] shrink-0 flex-col border-b border-hairline bg-panel p-3">
            <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex items-center gap-2">
                <div className="flex items-center gap-0.5 rounded bg-subtle p-0.5 text-[10.5px]">
                  <button
                    type="button"
                    onClick={() => setCenterChartMode("quadrant")}
                    className={`flex items-center gap-1 rounded px-2 py-0.5 font-medium ${
                      centerChartMode === "quadrant"
                        ? "bg-panel font-bold text-up"
                        : "text-ink2 hover:text-ink1"
                    }`}
                  >
                    <Compass className="h-3 w-3" />
                    主线象限星图
                  </button>
                  <button
                    type="button"
                    onClick={() => setCenterChartMode("intraday")}
                    className={`flex items-center gap-1 rounded px-2 py-0.5 font-medium ${
                      centerChartMode === "intraday"
                        ? "bg-panel font-bold text-optic"
                        : "text-ink2 hover:text-ink1"
                    }`}
                  >
                    <LineChart className="h-3 w-3" />
                    5分钟分时脉冲
                  </button>
                </div>
                <span className="text-sm font-bold text-ink1">{detail?.theme_name || "主线题材"}</span>
                {detail && (
                  <span
                    className={`font-mono-num rounded px-1.5 py-0.5 text-xs font-bold ${
                      detail.stats.pct_chg >= 0 ? "bg-up/15 text-up" : "bg-down/15 text-down"
                    }`}
                  >
                    {fmtPct(detail.stats.pct_chg)}
                  </span>
                )}
              </div>
              {detail && (
                <div className="font-mono-num flex items-center gap-3 text-[11px] text-ink2">
                  <span>
                    主力净额{" "}
                    <b className={detail.stats.main_net_yi >= 0 ? "text-up" : "text-down"}>
                      {detail.stats.main_net_yi >= 0 ? "+" : ""}
                      {detail.stats.main_net_yi.toFixed(2)}亿
                    </b>
                  </span>
                  <span>
                    成交 <b className="text-ink1">{detail.stats.amount_yi.toFixed(0)}亿</b>
                  </span>
                  <span>
                    强度 <b className="text-gold">{Math.round(detail.stats.strength)}</b>
                  </span>
                </div>
              )}
            </div>
            <div className="relative min-h-0 flex-1">
              {centerChartMode === "quadrant" ? (
                <ThemeQuadrantChart
                  themes={board?.themes ?? []}
                  selectedSym={selectedSym}
                  opticTheme={opticTheme}
                  onSelectTheme={(tsym) => setSelectedSym(tsym)}
                />
              ) : detail && detail.intraday.minutes.length > 0 ? (
                <canvas ref={canvasRef} />
              ) : loadingDetail ? (
                <ChartSkeleton heightClass="h-full" label="正在加载 5 分钟题材强弱曲线" />
              ) : (
                <div className="flex h-full items-center justify-center text-xs text-ink2">
                  暂无该题材盘中分时脉冲记录
                </div>
              )}
            </div>
          </div>

          {/* Middle Strip: Matched Theme Catalyst Logic & Popularity Resonance */}
          {detail && ((detail.catalysts?.length ?? 0) > 0 || (detail.hot_stocks?.length ?? 0) > 0) && (
            <div className="shrink-0 space-y-1.5 border-b border-hairline bg-rail/80 px-3 py-2 text-[11px]">
              {(detail.catalysts?.length ?? 0) > 0 && (
                <div className="flex items-start gap-2">
                  <span className="mt-0.5 shrink-0 rounded bg-optic/15 px-1.5 py-0.5 text-[10px] font-semibold text-optic">
                    催化逻辑
                  </span>
                  <div className="min-w-0 flex-1 space-y-0.5">
                    {detail.catalysts!.slice(0, 2).map((cat) => (
                      <div key={cat.news_id} className="truncate text-ink1" title={cat.summary || cat.title}>
                        <span className="font-mono-num mr-1.5 text-[10px] text-ink2">{cat.pub_time}</span>
                        <span className="font-medium">{cat.title}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
              {(detail.hot_stocks?.length ?? 0) > 0 && (
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="shrink-0 text-[10px] font-semibold text-ink2">
                    板块人气聚焦（{detail.hot_count ?? 0}只
                    {(detail.crowded_count ?? 0) > 0 ? ` · ${detail.crowded_count}只高拥挤预警` : ""}）：
                  </span>
                  {detail.hot_stocks!.map((hs) => (
                    <button
                      key={hs.symbol}
                      type="button"
                      onClick={() =>
                        selectStock(hs.symbol, true, {
                          title: `${detail.theme_name} 人气焦点`,
                          items: detail.hot_stocks!.map((x) => ({
                            symbol: x.symbol,
                            name: x.name,
                            tag: `#${x.rank_num} ${x.signal_label}`,
                          })),
                        })
                      }
                      onContextMenu={(e) => {
                        e.preventDefault();
                        openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: hs.symbol, name: hs.name });
                      }}
                      className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[10px] font-medium transition-colors hover:border-optic ${
                        hs.signal_tone === "warn"
                          ? "border-purpleWarn/50 bg-purpleWarn/12 text-purpleWarn"
                          : hs.signal_tone === "up"
                          ? "border-up/40 bg-up/12 text-up"
                          : "border-hairline bg-panel text-ink1"
                      }`}
                    >
                      <span className="font-mono-num">#{hs.rank_num}</span>
                      <span>{hs.name}</span>
                      <span className="opacity-80">· {hs.signal_label}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Lower: Real Constituent Stocks Table */}
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden p-3">
            <div className="mb-2 flex items-center justify-between text-xs">
              <span className="font-bold text-ink1">
                板块真实成分股阵型（前排领涨 · 容量中军 · 强势助攻 · 炸板警示）
              </span>
              <span className="font-mono-num text-[11px] text-ink2">
                展示前 {detail?.constituents.length ?? 0} 只核心标的
              </span>
            </div>

            <div className="panel-card flex-1 overflow-auto">
              <table className="w-full min-w-[640px] text-left text-xs">
                <thead className="sticky top-0 z-10 border-b border-hairline bg-subtle text-[11px] text-ink2">
                  <tr>
                    <th className="px-3 py-2 font-medium">阵型定位</th>
                    <th className="px-3 py-2 font-medium">股票名称 / 代码</th>
                    <th className="px-3 py-2 text-right font-medium">
                      <button
                        type="button"
                        onClick={() => toggleCSort("pctChg")}
                        className={`inline-flex items-center justify-end gap-1 transition-colors hover:text-ink1 ${
                          cSortCol === "pctChg" ? "font-bold text-optic" : ""
                        }`}
                      >
                        现价 / 涨幅
                        {cSortCol === "pctChg" ? (
                          cSortAsc ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />
                        ) : (
                          <ArrowUpDown className="h-3 w-3 opacity-45" />
                        )}
                      </button>
                    </th>
                    <th className="px-3 py-2 text-right font-medium">
                      <button
                        type="button"
                        onClick={() => toggleCSort("amountYi")}
                        className={`inline-flex items-center justify-end gap-1 transition-colors hover:text-ink1 ${
                          cSortCol === "amountYi" ? "font-bold text-optic" : ""
                        }`}
                      >
                        成交额
                        {cSortCol === "amountYi" ? (
                          cSortAsc ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />
                        ) : (
                          <ArrowUpDown className="h-3 w-3 opacity-45" />
                        )}
                      </button>
                    </th>
                    <th className="px-3 py-2 text-right font-medium">
                      <button
                        type="button"
                        onClick={() => toggleCSort("boards")}
                        className={`inline-flex items-center justify-end gap-1 transition-colors hover:text-ink1 ${
                          cSortCol === "boards" ? "font-bold text-optic" : ""
                        }`}
                      >
                        连板 / 首封 / 封单
                        {cSortCol === "boards" ? (
                          cSortAsc ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />
                        ) : (
                          <ArrowUpDown className="h-3 w-3 opacity-45" />
                        )}
                      </button>
                    </th>
                    <th className="px-3 py-2 text-right font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-hairline">
                  {loadingDetail && sortedConstituents.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="p-2">
                        <TableRowsSkeleton rows={5} cols={5} compact />
                      </td>
                    </tr>
                  ) : !detail || sortedConstituents.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="py-10 text-center text-ink2">
                        点击左侧题材查看真实成分股
                      </td>
                    </tr>
                  ) : (
                    sortedConstituents.map((c) => {
                      const constituentQueue = {
                        title: `${detail.theme_name} 成分股阵型`,
                        items: sortedConstituents.map((x) => ({
                          symbol: x.symbol,
                          name: x.name,
                          tag: x.boards > 0 ? `${x.boards}板 · ${x.roleGroup}` : x.roleGroup,
                        })),
                      };
                      return (
                      <tr
                        key={c.symbol}
                        onContextMenu={(e) => {
                          e.preventDefault();
                          openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: c.symbol, name: c.name });
                        }}
                        className="group transition-colors duration-150 hover:bg-subtle/60"
                      >
                        <td className="px-3 py-2">
                          <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${roleBadgeStyle(c.roleGroup)}`}>
                            {c.roleGroup}
                          </span>
                        </td>
                        <td className="px-3 py-2">
                          <button
                            type="button"
                            onClick={() => selectStock(c.symbol, true, constituentQueue)}
                            className="font-bold text-ink1 hover:text-optic"
                          >
                            {c.name}
                          </button>
                          <span className="font-mono-num ml-1.5 text-[10px] text-ink2">{c.code}</span>
                        </td>
                        <td className="font-mono-num px-3 py-2 text-right">
                          <span className="mr-1.5 font-semibold text-ink1">{fmtPrice(c.price)}</span>
                          <span className={c.pctChg >= 0 ? "text-up font-bold" : "text-down font-bold"}>
                            {fmtPct(c.pctChg)}
                          </span>
                        </td>
                        <td className="font-mono-num px-3 py-2 text-right text-ink2">
                          {c.amountYi.toFixed(1)}亿
                        </td>
                        <td className="font-mono-num px-3 py-2 text-right text-[11px]">
                          {c.boards > 0 ? (
                            <span className="text-up font-semibold">
                              {c.boards}板 · {c.firstTime || "—"} · 封{c.fdAmountYi.toFixed(1)}亿
                            </span>
                          ) : c.isBreak ? (
                            <span className="text-purpleWarn">盘中炸板</span>
                          ) : (
                            <span className="text-ink2">—</span>
                          )}
                        </td>
                        <td className="px-3 py-2 text-right">
                          <div className="flex items-center justify-end gap-1">
                            <button
                              type="button"
                              onClick={() => openDualCompare(c.symbol)}
                              className="rounded border border-hairline bg-subtle/80 px-1.5 py-0.5 text-[10px] text-ink2 opacity-0 transition-opacity duration-150 hover:border-optic/60 hover:text-optic group-hover:opacity-100"
                            >
                              对比
                            </button>
                            <button
                              type="button"
                              onClick={() => openDrillModal({ symbol: c.symbol, mode: "target" })}
                              className="rounded border border-hairline bg-subtle/80 px-1.5 py-0.5 text-[10px] text-ink2 opacity-0 transition-opacity duration-150 hover:border-gold/60 hover:text-gold group-hover:opacity-100"
                            >
                              练盘
                            </button>
                            <button
                              type="button"
                              onClick={() => selectStock(c.symbol, true, constituentQueue)}
                              className="rounded border border-hairline bg-subtle px-2 py-0.5 text-[11px] text-ink1 hover:border-optic"
                            >
                              看K线
                            </button>
                            <button
                              type="button"
                              onClick={() => handleQuickPool(c.symbol, c.name)}
                              className="rounded bg-optic/15 px-2 py-0.5 text-[11px] text-optic hover:bg-optic hover:text-slate-950"
                            >
                              +入池
                            </button>
                          </div>
                        </td>
                      </tr>
                    );})
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </section>

        {/* RIGHT PANE: Real 5-Min Intraday Anomaly Timeline, Wind-Mouth Leaders & Catalyst News */}
        <aside className="flex w-full shrink-0 flex-col border-t border-hairline bg-rail lg:w-[320px] lg:border-l lg:border-t-0">
          <div className="grid grid-cols-3 border-b border-hairline bg-panel text-[11px]">
            <button
              type="button"
              onClick={() => setRightTab("timeline")}
              className={`flex items-center justify-center gap-1 whitespace-nowrap py-2.5 font-semibold transition-colors ${
                rightTab === "timeline"
                  ? "border-b-2 border-optic text-optic"
                  : "text-ink2 hover:text-ink1"
              }`}
            >
              <Radio className="h-3 w-3" />
              异动时间轴
            </button>
            <button
              type="button"
              onClick={() => setRightTab("leaders")}
              className={`flex items-center justify-center gap-1 whitespace-nowrap py-2.5 font-semibold transition-colors ${
                rightTab === "leaders"
                  ? "border-b-2 border-up text-up"
                  : "text-ink2 hover:text-ink1"
              }`}
            >
              <Zap className="h-3 w-3" />
              风口龙头
            </button>
            <button
              type="button"
              onClick={() => setRightTab("catalysts")}
              className={`flex items-center justify-center gap-1 whitespace-nowrap py-2.5 font-semibold transition-colors ${
                rightTab === "catalysts"
                  ? "border-b-2 border-gold text-gold"
                  : "text-ink2 hover:text-ink1"
              }`}
            >
              <Newspaper className="h-3 w-3" />
              催化快讯
            </button>
          </div>

          <div className="max-h-80 flex-1 divide-y divide-hairline overflow-y-auto lg:max-h-none">
            {rightTab === "timeline" ? (
              (board?.timeline ?? []).length === 0 ? (
                <div className="py-12 text-center text-xs text-ink2">暂无盘中分钟级异动记录</div>
              ) : (
                board!.timeline.map((ev) => (
                  <button
                    key={ev.id}
                    type="button"
                    onClick={() => setSelectedSym(ev.theme_symbol)}
                    className="flex w-full items-start justify-between gap-2 px-3 py-2 text-left text-xs hover:bg-subtle/70"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <span className="font-mono-num text-[10px] text-ink2">{ev.time}</span>
                        <span
                          className={`rounded px-1 py-0.5 text-[10px] font-semibold ${
                            ev.kind === "急拉点火"
                              ? "bg-up/15 text-up"
                              : ev.kind === "资金抽血"
                              ? "bg-down/15 text-down"
                              : "bg-gold/15 text-gold"
                          }`}
                        >
                          {ev.kind}
                        </span>
                      </div>
                      <div className="mt-1 truncate font-semibold text-ink1">{ev.theme_name}</div>
                    </div>
                    <span className={`font-mono-num shrink-0 font-bold ${ev.pct_chg >= 0 ? "text-up" : "text-down"}`}>
                      {fmtPct(ev.pct_chg)}
                    </span>
                  </button>
                ))
              )
            ) : rightTab === "leaders" ? (
              (board?.wind_leaders ?? []).length === 0 ? (
                <div className="py-12 text-center text-xs text-ink2">暂无风口龙头数据</div>
              ) : (
                board!.wind_leaders.map((wl) => (
                  <div
                    key={wl.symbol}
                    onContextMenu={(e) => {
                      e.preventDefault();
                      openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: wl.symbol, name: wl.name });
                    }}
                    className="space-y-1 px-3 py-2.5 text-xs hover:bg-subtle/50"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <button
                        type="button"
                        onClick={() =>
                          selectStock(wl.symbol, true, {
                            title: "全市场风口龙头",
                            items: board!.wind_leaders.map((x) => ({
                              symbol: x.symbol,
                              name: x.name,
                            })),
                          })
                        }
                        className="font-bold text-ink1 hover:text-optic"
                      >
                        {wl.name}{" "}
                        <span className="font-mono-num text-[10px] font-normal text-ink2">
                          {wl.symbol.split(".")[0]}
                        </span>
                      </button>
                      <span className={`font-mono-num font-bold ${wl.pct_chg >= 0 ? "text-up" : "text-down"}`}>
                        {fmtPct(wl.pct_chg)}
                      </span>
                    </div>
                    <div className="font-mono-num flex items-center justify-between text-[10px] text-ink2">
                      <span>
                        主力净流{" "}
                        <b className={wl.main_net_yi >= 0 ? "text-up" : "text-down"}>
                          {wl.main_net_yi >= 0 ? "+" : ""}
                          {wl.main_net_yi.toFixed(2)}亿
                        </b>
                      </span>
                      <button
                        type="button"
                        onClick={() => handleQuickPool(wl.symbol, wl.name)}
                        className="flex items-center gap-0.5 text-optic hover:underline"
                      >
                        <FolderPlus className="h-3 w-3" />
                        入池分析
                      </button>
                    </div>
                    {wl.themes && (
                      <p className="line-clamp-1 text-[10px] text-ink2/90">{wl.themes}</p>
                    )}
                  </div>
                ))
              )
            ) : (board?.catalyst_feed ?? []).length === 0 ? (
              <div className="py-12 text-center text-xs text-ink2">暂无当日涨停逻辑与催化快讯</div>
            ) : (
              board!.catalyst_feed!.map((nw) => (
                <div key={nw.news_id} className="space-y-1 px-3 py-2.5 text-xs hover:bg-subtle/50">
                  <div className="flex items-center justify-between gap-1 text-[10px]">
                    <div className="flex items-center gap-1">
                      <span
                        className={`rounded px-1 py-0.5 font-semibold ${
                          nw.sentiment_tag === "风险提示"
                            ? "bg-purpleWarn/15 text-purpleWarn"
                            : "bg-optic/15 text-optic"
                        }`}
                      >
                        {nw.source}
                      </span>
                      <span className="text-ink2">{nw.sentiment_tag}</span>
                    </div>
                    <span className="font-mono-num text-ink2">{nw.pub_time}</span>
                  </div>
                  <div className="font-semibold leading-snug text-ink1">{nw.title}</div>
                  {nw.summary && nw.summary !== nw.title && (
                    <p className="line-clamp-2 text-[10.5px] leading-relaxed text-ink2">{nw.summary}</p>
                  )}
                  {(nw.symbols?.length ?? 0) > 0 && (
                    <div className="flex flex-wrap gap-1 pt-0.5">
                      {nw.symbols!.slice(0, 3).map((sym) => (
                        <button
                          key={sym}
                          type="button"
                          onClick={() => selectStock(sym, true)}
                          className="font-mono-num rounded border border-hairline bg-panel px-1.5 py-0.5 text-[10px] text-optic hover:border-optic"
                        >
                          {sym.split(".")[0]} ➔
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}

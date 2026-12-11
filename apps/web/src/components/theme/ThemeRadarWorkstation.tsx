"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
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
import { ArrowLeft, Compass, Flame, LineChart, RefreshCw } from "lucide-react";
import { ChartSkeleton } from "@/components/shared/SkeletonLoader";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { api } from "@/lib/api";
import { fmtPct } from "@/lib/formatters";
import { VIEW_LABELS } from "@/lib/routes";
import { persistSopPicks } from "@/lib/sopSync";
import { getThemeColors } from "@/lib/themeColors";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type {
  ThemeRadarBoardPayload,
  ThemeRadarDetailPayload,
} from "@/types/terminal";
import { ThemeConstituentsTable } from "./ThemeConstituentsTable";
import { ThemeQuadrantChart } from "./ThemeQuadrantChart";
import { ThemeRadarListPane, type ThemeSortKey } from "./ThemeRadarListPane";
import { ThemeRadarRightPane } from "./ThemeRadarRightPane";
import { TrendRotationRadarView } from "./TrendRotationRadarView";

Chart.register(
  LineController,
  LineElement,
  PointElement,
  LinearScale,
  CategoryScale,
  Tooltip,
  Legend,
  Filler
);

/** Locked 3-Pane Real-Time Theme Wind-Mouth Monitor (全市场题材风口实盘监控). */
export function ThemeRadarWorkstation() {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const accessToken = useAuthStore((s) => s.accessToken);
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
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();

  const [radarEngineMode, setRadarEngineMode] = useState<"trend" | "short">("trend");
  const [sortBy, setSortBy] = useState<ThemeSortKey>("strength");
  const [searchQ, setSearchQ] = useState("");
  const [board, setBoard] = useState<ThemeRadarBoardPayload | null>(null);
  const [boardError, setBoardError] = useState<string | null>(null);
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
    setBoardError(null);
    api
      .themeRadarBoard(sortBy, searchQ)
      .then((res) => {
        setBoard(res);
        setBoardError(null);
        setSelectedSym((prev) => {
          if (prev && res.themes.some((t) => t.theme_symbol === prev)) return prev;
          return res.themes[0]?.theme_symbol || "";
        });
      })
      .catch((err) => {
        setBoardError(err instanceof Error && err.message ? err.message : "题材榜单加载失败，请点击刷新重试");
      })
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

    const pal = getThemeColors(opticTheme, colorScheme);
    const curveColors = [pal.up, pal.optic, pal.gold];
    const gridCol = pal.grid;
    const txtCol = pal.axisText;
    const ctx2d = canvas.getContext("2d");
    const primaryGrad = ctx2d
      ? (() => {
          const g = ctx2d.createLinearGradient(0, 0, 0, 210);
          g.addColorStop(0, pal.upRgba(0.24));
          g.addColorStop(1, pal.upRgba(0.0));
          return g;
        })()
      : pal.upRgba(0.08);

    chartInstRef.current = new Chart(canvas, {
      type: "line",
      data: {
        labels: mins,
        datasets: curves.map((c, idx) => ({
          label: c.theme_name,
          data: c.points,
          borderColor: curveColors[idx % curveColors.length],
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
            backgroundColor: pal.tooltipBg,
            borderColor: pal.tooltipBorder,
            borderWidth: 1,
            titleColor: pal.tooltipText,
            bodyColor: pal.tooltipBody,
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
  }, [detail, opticTheme, colorScheme, centerChartMode]);

  const handleQuickPool = async (symbol: string, name: string) => {
    if (!accessToken) {
      openGuestAuthGate("登录后可将题材风口核心标的加入研选作战池并云端同步");
      return;
    }
    try {
      const updated = await api.addResearchPool(
        accessToken,
        [symbol],
        `题材风口·${detail?.theme_name || "主线"}`
      );
      setResearchPool(updated);
      const clean = symbol.toUpperCase();
      if (!sopPicks.includes(clean)) {
        await persistSopPicks(accessToken, [...sopPicks, clean]);
      }
      pushToast({ title: `已加入「明日作战池」并完成量化风控评级：${name}`, tone: "success" });
    } catch (err) {
      pushToast({ title: "入池失败", description: String(err), tone: "danger" });
    }
  };

  const summary = board?.market_summary;

  return (
    <div className="flex flex-col bg-app lg:h-full lg:min-h-0 lg:overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-panel px-4 py-2 text-xs">
        {boardError && (
          <div className="flex w-full items-center justify-between rounded-lg border border-statusDanger/35 bg-statusDanger/10 px-3 py-1.5 text-[11px] text-statusDanger">
            <span>{boardError}</span>
            <button
              type="button"
              onClick={loadBoard}
              className="rounded border border-statusDanger/50 px-2 py-0.5 font-semibold hover:bg-statusDanger hover:text-white"
            >
              重试
            </button>
          </div>
        )}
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
            全市场主线与题材雷达
          </span>
          <div className="flex items-center gap-0.5 rounded bg-subtle p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => setRadarEngineMode("trend")}
              className={`rounded px-2 py-0.5 font-semibold transition-colors ${
                radarEngineMode === "trend"
                  ? "bg-panel text-up shadow-sm"
                  : "text-ink2 hover:text-ink1"
              }`}
            >
              趋势轮动·大类主线
            </button>
            <button
              type="button"
              onClick={() => setRadarEngineMode("short")}
              className={`rounded px-2 py-0.5 font-semibold transition-colors ${
                radarEngineMode === "short"
                  ? "bg-panel text-optic shadow-sm"
                  : "text-ink2 hover:text-ink1"
              }`}
            >
              短线风口·盘中强弱
            </button>
          </div>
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

      {radarEngineMode === "trend" ? (
        <TrendRotationRadarView onQuickPool={handleQuickPool} />
      ) : (
      <div className="flex min-h-0 flex-1 flex-col lg:flex-row lg:overflow-hidden">
        <ThemeRadarListPane
          themes={board?.themes ?? []}
          selectedSym={selectedSym}
          searchQ={searchQ}
          sortBy={sortBy}
          onSearchChange={setSearchQ}
          onSortChange={setSortBy}
          onSelectTheme={setSelectedSym}
        />

        <section className="flex min-w-0 flex-1 flex-col overflow-hidden">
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
                  onSelectTheme={setSelectedSym}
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

          <ThemeConstituentsTable
            detail={detail}
            sortedConstituents={sortedConstituents}
            loadingDetail={loadingDetail}
            cSortCol={cSortCol}
            cSortAsc={cSortAsc}
            onToggleSort={toggleCSort}
            onSelectStock={selectStock}
            onOpenContextMenu={openStockContextMenu}
            onOpenDualCompare={openDualCompare}
            onOpenDrill={(symbol) => openDrillModal({ symbol, mode: "target" })}
            onQuickPool={(sym, nm) => void handleQuickPool(sym, nm)}
          />
        </section>

        <ThemeRadarRightPane
          board={board}
          rightTab={rightTab}
          onRightTabChange={setRightTab}
          onSelectTheme={setSelectedSym}
          onSelectStock={selectStock}
          onOpenContextMenu={openStockContextMenu}
          onQuickPool={(sym, nm) => void handleQuickPool(sym, nm)}
        />
      </div>
      )}
    </div>
  );
}

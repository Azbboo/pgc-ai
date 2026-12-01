"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  BellPlus,
  CheckCircle2,
  FolderPlus,
  LayoutGrid,
  LineChart,
  PanelRightClose,
  PanelRightOpen,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Star,
  Table2,
  Target,
  Trash2,
  Trophy,
  XCircle,
} from "lucide-react";
import { PriceRulerBar } from "@/components/shared/PriceRulerBar";
import { ChartSkeleton, TableRowsSkeleton } from "@/components/shared/SkeletonLoader";
import { api } from "@/lib/api";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type {
  ResearchPoolItem,
  StrategyArenaPayload,
  StrategyId,
} from "@/types/terminal";
import { ScreenerQuadrantChart } from "./ScreenerQuadrantChart";
import { StrategyEvolutionPanel } from "./StrategyEvolutionPanel";

type ScreenerWorkspaceMode = "radar" | "evolution";
type RadarDisplayMode = "split" | "chart" | "table";
type ScreenerSortCol = "score" | "pct_chg" | "amount_yi" | "sector_zt_count";

function gradeBadgeClass(grade: ResearchPoolItem["ai_grade"]) {
  if (grade === "S") return "border-up/60 bg-up/15 text-up";
  if (grade === "A") return "border-optic/60 bg-optic/15 text-optic";
  if (grade === "B") return "border-gold/50 bg-gold/15 text-gold";
  return "border-down/50 bg-down/15 text-down";
}

function suitabilityPillClass(tone: "up" | "gold" | "optic" | "down") {
  if (tone === "up") return "bg-up/15 text-up border-up/40";
  if (tone === "gold") return "bg-gold/15 text-gold border-gold/40";
  if (tone === "down") return "bg-down/15 text-down border-down/40";
  return "bg-optic/15 text-optic border-optic/40";
}

export function StockScreenerWorkspace() {
  const accessToken = useTerminalStore((s) => s.accessToken);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const openDualCompare = useTerminalStore((s) => s.openDualCompare);
  const openDrillModal = useTerminalStore((s) => s.openDrillModal);
  const researchPool = useTerminalStore((s) => s.researchPool);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const setMonitorRules = useTerminalStore((s) => s.setMonitorRules);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const setSopFields = useTerminalStore((s) => s.setSopFields);
  const setCustomPrices = useTerminalStore((s) => s.setCustomPrices);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectToLogin = useAuthRedirect();

  const [mode, setMode] = useState<ScreenerWorkspaceMode>("radar");
  const [displayMode, setDisplayMode] = useState<RadarDisplayMode>("split");
  const [poolCollapsed, setPoolCollapsed] = useState(false);
  const [strategyId, setStrategyId] = useState<StrategyId>("first_board_pullback");
  const [arena, setArena] = useState<StrategyArenaPayload | null>(null);
  const [loading, setLoading] = useState(false);

  const [selectedSyms, setSelectedSyms] = useState<string[]>([]);
  const [analyzing, setAnalyzing] = useState(false);
  const [reanalyzing, setReanalyzing] = useState(false);
  const [auditingPool, setAuditingPool] = useState(false);
  const [sortCol, setSortCol] = useState<ScreenerSortCol>("score");
  const [sortAsc, setSortAsc] = useState(false);

  const toggleSortCol = (col: ScreenerSortCol) => {
    if (sortCol === col) {
      setSortAsc((prev) => !prev);
    } else {
      setSortCol(col);
      setSortAsc(false);
    }
  };

  const fetchPool = useCallback(() => {
    api
      .getResearchPool(accessToken)
      .then((res) => setResearchPool(res))
      .catch(() => {});
  }, [accessToken, setResearchPool]);

  const fetchArena = useCallback(() => {
    setLoading(true);
    setSelectedSyms([]);
    api
      .strategyArena(strategyId)
      .then((res) => setArena(res))
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [strategyId]);

  useEffect(() => {
    fetchPool();
  }, [fetchPool]);

  useEffect(() => {
    fetchArena();
  }, [fetchArena]);

  const toggleSelect = (sym: string) => {
    setSelectedSyms((prev) => (prev.includes(sym) ? prev.filter((x) => x !== sym) : [...prev, sym]));
  };

  const activeStrategySummary = arena?.strategies.find((s) => s.strategy_id === strategyId) ?? null;

  const handleAddToBattlePlan = async (symbols: string[]) => {
    if (symbols.length === 0) return;
    setAnalyzing(true);
    try {
      const stratName = arena?.selected_strategy.name || "选股策略";
      const updated = await api.addResearchPool(accessToken, symbols, stratName, {
        source_strategy: strategyId,
      });
      setResearchPool(updated);
      // Sync seamlessly into Tomorrow's Plan list so Review & Watch share one unified pool
      const merged = Array.from(new Set([...sopPicks, ...symbols.map((s) => s.toUpperCase())])).slice(0, 15);
      setSopFields({ sopPicks: merged });
      setSelectedSyms([]);
      pushToast({
        title: `已加入「明日作战池」并完成 AI 分级 (${symbols.length} 只)`,
        description: "已同步至盘后明日计划，点「同步盯盘」可一键挂低吸与止损提醒",
        tone: "success",
      });
    } catch (err) {
      pushToast({ title: "加入作战池失败", description: String(err), tone: "danger" });
    } finally {
      setAnalyzing(false);
    }
  };

  const handleReanalyze = async () => {
    setReanalyzing(true);
    try {
      const updated = await api.reanalyzeResearchPool(accessToken);
      setResearchPool(updated);
      pushToast({ title: "已按最新行情重评全部作战标的", tone: "success" });
    } catch (err) {
      pushToast({ title: "重评失败", description: String(err), tone: "danger" });
    } finally {
      setReanalyzing(false);
    }
  };

  const handleAuditPool = async () => {
    setAuditingPool(true);
    try {
      const res = await api.auditBattlePlan(accessToken);
      setResearchPool(res.items);
      pushToast({
        title: res.audited > 0 ? `已完成 ${res.audited} 只作战标的次日实盘验真` : "当前作战标的待下一个交易日收盘后验真",
        tone: res.audited > 0 ? "success" : "info",
      });
    } catch (err) {
      pushToast({ title: "作战池验真失败", description: String(err), tone: "danger" });
    } finally {
      setAuditingPool(false);
    }
  };

  const handleUpdatePlannedPct = async (item: ResearchPoolItem, pct: number) => {
    try {
      const updated = await api.updateBattlePlanMeta(accessToken, item.symbol, { planned_pct: pct });
      setResearchPool(updated);
    } catch {
      // ignore
    }
  };

  const handleDeletePool = async (poolId: string, name: string) => {
    try {
      const updated = await api.deleteResearchPool(accessToken, poolId);
      setResearchPool(updated);
      pushToast({ title: `已移出作战池：${name}`, tone: "info" });
    } catch {
      // ignore
    }
  };

  const handleSyncWatchAndAlerts = async (item: ResearchPoolItem) => {
    if (!accessToken) {
      redirectToLogin("登录后可一键推入看盘「今日作战」分组并挂载低吸+止损提醒");
      return;
    }
    try {
      const wl = await api.addWatchlist(accessToken, item.symbol, "今日作战");
      setWatchlist(wl.groups, wl.items);
      await api.createMonitorRule(accessToken, {
        symbol: item.symbol,
        name: item.name,
        rule_type: "PRICE_BELOW",
        threshold: item.strike_high,
        note: `作战低吸提醒（${fmtPrice(item.strike_low)}~${fmtPrice(item.strike_high)}）`,
      });
      await api.createMonitorRule(accessToken, {
        symbol: item.symbol,
        name: item.name,
        rule_type: "STOP_LOSS",
        threshold: item.stop_price,
        note: "作战纪律止损预警",
      });
      const [rules, updatedPool] = await Promise.all([
        api.getMonitorRules(accessToken),
        api.updateBattlePlanMeta(accessToken, item.symbol, { alerts_mounted: true, plan_status: "READY" }),
      ]);
      setMonitorRules(rules);
      setResearchPool(updatedPool);
      pushToast({
        title: `已打通看盘与提醒：${item.name}`,
        description: `已入「今日作战」自选 · 低吸 ≤ ${fmtPrice(item.strike_high)} · 止损 ≤ ${fmtPrice(item.stop_price)}`,
        tone: "success",
      });
    } catch (err) {
      pushToast({ title: "同步盯盘失败", description: String(err), tone: "danger" });
    }
  };

  const handleInspectBattleStock = (item: ResearchPoolItem, queue: { title: string; items: Array<{ symbol: string; name: string; tag?: string }> }) => {
    setCustomPrices({
      trig: Number(((item.strike_low + item.strike_high) / 2).toFixed(2)),
      stop: item.stop_price,
      target: item.target_price,
    });
    selectStock(item.symbol, true, queue);
  };

  const inPoolSet = new Set(researchPool.map((p) => p.symbol));
  const sCount = researchPool.filter((x) => x.ai_grade === "S").length;
  const aCount = researchPool.filter((x) => x.ai_grade === "A").length;
  const totalPlannedPct = researchPool.reduce((acc, x) => acc + (x.planned_pct ?? 0), 0);

  const items = useMemo(() => {
    const raw = arena?.items ?? [];
    const copy = [...raw];
    copy.sort((a, b) => {
      const va = a[sortCol] ?? 0;
      const vb = b[sortCol] ?? 0;
      return sortAsc ? va - vb : vb - va;
    });
    return copy;
  }, [arena?.items, sortCol, sortAsc]);
  const arenaQueue = {
    title: arena?.selected_strategy.name || "策略选股",
    items: items.map((x) => ({ symbol: x.symbol, name: x.name, tag: `${x.grade}级 · ${x.signal_tag}` })),
  };

  return (
    <div className="flex flex-col bg-app lg:h-[calc(100vh-44px)] lg:flex-row lg:overflow-hidden">
      {/* LEFT MAIN AREA: Dual Mode (今日选股雷达 <-> 战绩验真与AI进化) */}
      <section className="flex min-w-0 flex-1 flex-col overflow-hidden">
        {/* Top Dual-Mode Switcher + Global Emotion & Sync Strip */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-panel px-4 py-2">
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-0.5 rounded-lg border border-hairline bg-subtle p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setMode("radar")}
                className={`flex items-center gap-1.5 rounded-md px-3 py-1 font-semibold transition-colors ${
                  mode === "radar" ? "bg-panel text-ink1 shadow-sm" : "text-ink2 hover:text-ink1"
                }`}
              >
                <Target className="h-3.5 w-3.5 text-optic" />
                今日选股雷达（6策略）
              </button>
              <button
                type="button"
                onClick={() => setMode("evolution")}
                className={`flex items-center gap-1.5 rounded-md px-3 py-1 font-semibold transition-colors ${
                  mode === "evolution" ? "bg-panel text-ink1 shadow-sm" : "text-ink2 hover:text-ink1"
                }`}
              >
                <Trophy className="h-3.5 w-3.5 text-gold" />
                战绩验真与 AI 进化
                {(arena?.pending_proposals ?? 0) > 0 && (
                  <span className="font-mono-num rounded-full bg-up px-1.5 py-0.5 text-[9.5px] font-bold text-white">
                    {arena!.pending_proposals}
                  </span>
                )}
              </button>
            </div>

            {arena && (
              <span
                title={arena.emotion.today_banner}
                className="hidden items-center gap-1.5 rounded-md border border-gold/40 bg-gold/10 px-2 py-0.5 text-[11px] font-semibold text-gold lg:inline-flex"
              >
                <span>{arena.emotion.stage_label} {arena.emotion.temp}°</span>
                <span className="font-mono-num text-ink2">· 仓≤{arena.emotion.position_cap_pct}%</span>
              </span>
            )}
          </div>

          <div className="flex items-center gap-1.5 text-xs">
            {mode === "radar" && (
              <div className="flex items-center gap-0.5 rounded border border-hairline bg-subtle p-0.5 text-[10.5px]">
                <button
                  type="button"
                  onClick={() => setDisplayMode("split")}
                  className={`flex items-center gap-1 rounded px-2 py-0.5 ${
                    displayMode === "split" ? "bg-panel font-semibold text-ink1" : "text-ink2 hover:text-ink1"
                  }`}
                >
                  <LayoutGrid className="h-3 w-3" />
                  图+表
                </button>
                <button
                  type="button"
                  onClick={() => setDisplayMode("chart")}
                  className={`flex items-center gap-1 rounded px-2 py-0.5 ${
                    displayMode === "chart" ? "bg-panel font-semibold text-ink1" : "text-ink2 hover:text-ink1"
                  }`}
                >
                  <Activity className="h-3 w-3" />
                  战略象限图
                </button>
                <button
                  type="button"
                  onClick={() => setDisplayMode("table")}
                  className={`flex items-center gap-1 rounded px-2 py-0.5 ${
                    displayMode === "table" ? "bg-panel font-semibold text-ink1" : "text-ink2 hover:text-ink1"
                  }`}
                >
                  <Table2 className="h-3 w-3" />
                  明细表
                </button>
              </div>
            )}

            <button
              type="button"
              disabled={loading}
              onClick={fetchArena}
              className="flex items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 hover:border-optic/60"
            >
              <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
              刷新
            </button>

            <button
              type="button"
              onClick={() => setPoolCollapsed((c) => !c)}
              className="hidden items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink2 hover:border-optic/60 hover:text-ink1 lg:flex"
            >
              {poolCollapsed ? (
                <>
                  <PanelRightOpen className="h-3.5 w-3.5 text-optic" />
                  作战池({researchPool.length})
                </>
              ) : (
                <>
                  <PanelRightClose className="h-3.5 w-3.5" />
                  收起作战池
                </>
              )}
            </button>
          </div>
        </div>

        {mode === "evolution" ? (
          <StrategyEvolutionPanel
            initialFocusStrategy={strategyId}
            onEvolutionChanged={() => {
              fetchArena();
              fetchPool();
            }}
          />
        ) : (
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
            {/* Compact 6-Strategy Selector Rail + Quick Metrics */}
            <div className="shrink-0 space-y-2 border-b border-hairline bg-rail px-3.5 py-2">
              {/* 6 Competing Strategy Selector Cards (Clean 3x2 / 6x1 Grid with Generous Breathing Room) */}
              <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-3 2xl:grid-cols-6">
                {(arena?.strategies ?? []).map((st) => {
                  const active = st.strategy_id === strategyId;
                  return (
                    <button
                      key={st.strategy_id}
                      type="button"
                      onClick={() => setStrategyId(st.strategy_id)}
                      className={`flex flex-col justify-between rounded-lg border px-2.5 py-1.5 text-left transition-all ${
                        active
                          ? "border-optic bg-optic/12 ring-1 ring-optic/40"
                          : "border-hairline bg-panel hover:border-optic/45"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1.5">
                        <span className="truncate text-[11.5px] font-bold text-ink1">{st.short_name}</span>
                        <span
                          className={`shrink-0 rounded border px-1 py-0.5 text-[9px] font-bold ${suitabilityPillClass(
                            st.suit_tone
                          )}`}
                        >
                          {st.suitability}
                        </span>
                      </div>
                      <div className="font-mono-num mt-1 flex items-center justify-between text-[10px]">
                        <span className="text-ink2">
                          胜 <b className="text-ink1">{st.win_rate.toFixed(0)}%</b> · {st.version_tag}
                        </span>
                        <span className={st.avg_close_pct >= 0 ? "font-bold text-up" : "font-bold text-down"}>
                          {fmtPct(st.avg_close_pct)}
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>

              {/* Selected Strategy Quick Performance Strip + Batch CTA */}
              {activeStrategySummary && (
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-bold text-ink1">
                      {activeStrategySummary.name}（{activeStrategySummary.version_tag}）
                    </span>
                    <button
                      type="button"
                      onClick={() => setMode("evolution")}
                      className="font-mono-num flex items-center gap-2 rounded border border-hairline bg-panel px-2 py-0.5 text-[10.5px] hover:border-optic"
                    >
                      <span>验真 {activeStrategySummary.verified_picks} 笔</span>
                      <span>
                        给肉 <b className="text-gold">{activeStrategySummary.meat_rate.toFixed(0)}%</b>
                      </span>
                      <span>
                        大面{" "}
                        <b className={activeStrategySummary.big_noodle_rate >= 22 ? "text-down" : "text-ink1"}>
                          {activeStrategySummary.big_noodle_rate.toFixed(1)}%
                        </b>
                      </span>
                      <span className="font-sans font-semibold text-optic">战绩进化 ➔</span>
                    </button>
                  </div>

                  <div className="flex items-center gap-2">
                    <span className="font-mono-num text-ink2">
                      命中 <b className="text-ink1">{items.length}</b> 只
                    </span>
                    <button
                      type="button"
                      disabled={selectedSyms.length === 0 || analyzing}
                      onClick={() => handleAddToBattlePlan(selectedSyms)}
                      className="flex items-center gap-1 rounded bg-optic px-2.5 py-1 text-[11px] font-semibold text-slate-950 hover:opacity-90 disabled:opacity-40"
                    >
                      <Sparkles className="h-3.5 w-3.5" />
                      {analyzing
                        ? "AI 分级中..."
                        : selectedSyms.length > 0
                        ? `批量加入明日作战 (${selectedSyms.length})`
                        : "勾选加入明日作战"}
                    </button>
                  </div>
                </div>
              )}

              {arena?.emotion.stage_blocked && (
                <div className="flex items-center gap-1.5 rounded border border-down/45 bg-down/10 px-2.5 py-1 text-[11px] text-down">
                  <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
                  <span>
                    当前策略已开启「{arena.emotion.stage_label}期自动空仓保护」：下方候选仅供盘后观察复盘，不建议实盘重仓出手。
                  </span>
                </div>
              )}
            </div>

            {/* Scrollable Body: Strategic Quadrant Bubble Chart + Ranked Table */}
            <div className="flex-1 space-y-3 overflow-y-auto p-3">
              {loading && !arena ? (
                <div className="space-y-3">
                  <ChartSkeleton heightClass="h-[260px]" label="正在扫描全市场 5,500+ 只 A 股真实量价与资金记录" />
                  <TableRowsSkeleton rows={6} cols={5} />
                </div>
              ) : (
                <>
                  {(displayMode === "split" || displayMode === "chart") && arena && (
                    <ScreenerQuadrantChart
                      items={items}
                      quadrant={arena.selected_strategy.quadrant}
                      strategyName={arena.selected_strategy.name}
                      opticTheme={opticTheme}
                      inPoolSet={inPoolSet}
                      tall={displayMode === "chart"}
                      onSelectStock={(sym) => selectStock(sym, true, arenaQueue)}
                      onAddBattlePlan={(sym) => handleAddToBattlePlan([sym])}
                    />
                  )}

                  {(displayMode === "split" || displayMode === "table") && (
                    <div className="panel-card overflow-x-auto">
                      <table className="w-full min-w-[780px] text-left text-xs">
                        <thead className="border-b border-hairline bg-subtle/60 text-[11px] text-ink2">
                          <tr>
                            <th className="w-8 px-2.5 py-2 text-center">选</th>
                            <th className="px-2.5 py-2 font-medium">
                              <button
                                type="button"
                                onClick={() => toggleSortCol("score")}
                                className={`inline-flex items-center gap-1 transition-colors hover:text-ink1 ${
                                  sortCol === "score" ? "font-bold text-optic" : ""
                                }`}
                              >
                                标的 / 板块 / 评级
                                {sortCol === "score" ? (
                                  sortAsc ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />
                                ) : (
                                  <ArrowUpDown className="h-3 w-3 opacity-45" />
                                )}
                              </button>
                            </th>
                            <th className="px-2.5 py-2 text-right font-medium">
                              <button
                                type="button"
                                onClick={() => toggleSortCol("pct_chg")}
                                className={`inline-flex items-center justify-end gap-1 transition-colors hover:text-ink1 ${
                                  sortCol === "pct_chg" ? "font-bold text-optic" : ""
                                }`}
                              >
                                现价 / 涨幅
                                {sortCol === "pct_chg" ? (
                                  sortAsc ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />
                                ) : (
                                  <ArrowUpDown className="h-3 w-3 opacity-45" />
                                )}
                              </button>
                            </th>
                            <th className="px-2.5 py-2 text-right font-medium">
                              <button
                                type="button"
                                onClick={() => toggleSortCol("amount_yi")}
                                className={`inline-flex items-center justify-end gap-1 transition-colors hover:text-ink1 ${
                                  sortCol === "amount_yi" ? "font-bold text-optic" : ""
                                }`}
                              >
                                成交额 / 板块涨停
                                {sortCol === "amount_yi" ? (
                                  sortAsc ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />
                                ) : (
                                  <ArrowUpDown className="h-3 w-3 opacity-45" />
                                )}
                              </button>
                            </th>
                            <th className="px-2.5 py-2 font-medium">策略信号与股民白话解读</th>
                            <th className="px-2.5 py-2 text-right font-medium">操作</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-hairline">
                          {items.length === 0 ? (
                            <tr>
                              <td colSpan={6} className="py-10 text-center text-ink2">
                                今日该策略暂无符合严格条件的标的，可切换其他策略查看或查看战绩进化复盘。
                              </td>
                            </tr>
                          ) : (
                            items.map((it) => {
                              const checked = selectedSyms.includes(it.symbol);
                              const inPool = inPoolSet.has(it.symbol);
                              return (
                                <tr
                                  key={it.symbol}
                                  onContextMenu={(e) => {
                                    e.preventDefault();
                                    openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: it.symbol, name: it.name });
                                  }}
                                  className="group transition-colors duration-150 hover:bg-subtle/60"
                                >
                                  <td className="px-2.5 py-2 text-center">
                                    <input
                                      type="checkbox"
                                      checked={checked}
                                      onChange={() => toggleSelect(it.symbol)}
                                      className="h-3.5 w-3.5 cursor-pointer accent-optic"
                                    />
                                  </td>
                                  <td className="px-2.5 py-2">
                                    <div className="flex items-center gap-1.5">
                                      <span
                                        className={`rounded border px-1 py-0.5 text-[9.5px] font-bold ${gradeBadgeClass(
                                          it.grade
                                        )}`}
                                      >
                                        {it.grade}·{it.score.toFixed(0)}
                                      </span>
                                      <button
                                        type="button"
                                        onClick={() => selectStock(it.symbol, true, arenaQueue)}
                                        className="whitespace-nowrap font-bold text-ink1 hover:text-optic"
                                      >
                                        {it.name}
                                      </button>
                                      <span className="font-mono-num text-[10px] text-ink2">{it.code}</span>
                                    </div>
                                    <div className="mt-0.5 flex items-center gap-1 text-[10px] text-ink2">
                                      <span>{it.industry}</span>
                                      {it.quadrant.sweet && (
                                        <span className="rounded bg-gold/15 px-1 font-semibold text-gold">★甜区</span>
                                      )}
                                    </div>
                                  </td>
                                  <td className="font-mono-num px-2.5 py-2 text-right">
                                    <div className="font-semibold text-ink1">{fmtPrice(it.price)}</div>
                                    <div className={it.pct_chg >= 0 ? "text-up" : "text-down"}>
                                      {fmtPct(it.pct_chg)}
                                    </div>
                                  </td>
                                  <td className="font-mono-num px-2.5 py-2 text-right">
                                    <div className="font-semibold text-ink1">{it.amount_yi.toFixed(1)}亿</div>
                                    <div className="text-[10px] text-ink2">
                                      {it.sector_zt_count > 0 ? `板块 ${it.sector_zt_count} 涨停` : "独立走强"}
                                    </div>
                                  </td>
                                  <td className="px-2.5 py-2">
                                    <span className="inline-block rounded bg-optic/15 px-1.5 py-0.5 text-[10px] font-semibold text-optic">
                                      {it.signal_tag}
                                    </span>
                                    <p className="mt-1 text-[11px] text-ink2">{it.reason_brief}</p>
                                  </td>
                                  <td className="px-2.5 py-2 text-right">
                                    <div className="flex items-center justify-end gap-1">
                                      <button
                                        type="button"
                                        onClick={() => openDualCompare(it.symbol)}
                                        className="whitespace-nowrap rounded border border-hairline bg-subtle/80 px-1.5 py-1 text-[10px] text-ink2 opacity-0 transition-opacity duration-150 hover:border-optic/60 hover:text-optic group-hover:opacity-100"
                                      >
                                        对比
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => openDrillModal({ symbol: it.symbol, mode: "target" })}
                                        className="whitespace-nowrap rounded border border-hairline bg-subtle/80 px-1.5 py-1 text-[10px] text-ink2 opacity-0 transition-opacity duration-150 hover:border-gold/60 hover:text-gold group-hover:opacity-100"
                                      >
                                        练盘
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => selectStock(it.symbol, true, arenaQueue)}
                                        className="whitespace-nowrap rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 hover:border-optic"
                                      >
                                        看K线
                                      </button>
                                      <button
                                        type="button"
                                        disabled={analyzing}
                                        onClick={() => handleAddToBattlePlan([it.symbol])}
                                        className={`whitespace-nowrap rounded px-2 py-1 text-[11px] font-medium ${
                                          inPool
                                            ? "bg-gold/15 text-gold"
                                            : "bg-optic/15 text-optic hover:bg-optic hover:text-slate-950"
                                        }`}
                                      >
                                        {inPool ? "重评" : "+作战"}
                                      </button>
                                    </div>
                                  </td>
                                </tr>
                              );
                            })
                          )}
                        </tbody>
                      </table>
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        )}
      </section>

      {/* RIGHT PERSISTENT PANE: Unified Tomorrow Battle Plan (Collapsible for Full-Width Radar) */}
      {!poolCollapsed && (
      <aside className="flex w-full shrink-0 flex-col border-t border-hairline bg-rail lg:w-[365px] lg:border-l lg:border-t-0 xl:w-[392px]">
        <div className="flex items-center justify-between border-b border-hairline bg-panel px-3.5 py-2.5">
          <div>
            <div className="flex items-center gap-1.5 text-xs font-bold text-ink1">
              <Sparkles className="h-3.5 w-3.5 text-optic" />
              <span>统一明日作战池 · 买卖标尺与验真</span>
            </div>
            <div className="font-mono-num mt-0.5 flex items-center gap-2 text-[10px] text-ink2">
              <span>共 {researchPool.length} 只</span>
              <span className="text-up">S级 {sCount}</span>
              <span className="text-optic">A级 {aCount}</span>
              <span className={totalPlannedPct > (arena?.emotion.position_cap_pct ?? 70) ? "font-bold text-gold" : ""}>
                计划总仓 {totalPlannedPct}%
              </span>
            </div>
          </div>
          <div className="flex items-center gap-1">
            <button
              type="button"
              disabled={auditingPool || researchPool.length === 0}
              onClick={handleAuditPool}
              title="按最新收盘价回填作战标的次日真实表现"
              className="rounded border border-gold/45 bg-gold/10 px-2 py-1 text-[10.5px] font-semibold text-gold hover:bg-gold hover:text-slate-950 disabled:opacity-40"
            >
              {auditingPool ? "验真中" : "次日验真"}
            </button>
            <button
              type="button"
              disabled={reanalyzing || researchPool.length === 0}
              onClick={handleReanalyze}
              className="flex items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[10.5px] text-ink1 hover:border-optic/60 disabled:opacity-40"
            >
              <RefreshCw className={`h-3 w-3 ${reanalyzing ? "animate-spin" : ""}`} />
              重评
            </button>
          </div>
        </div>

        <div className="flex-1 space-y-2.5 overflow-y-auto p-3">
          {researchPool.length === 0 ? (
            <div className="rounded-lg border border-dashed border-hairline bg-panel/60 px-4 py-10 text-center text-xs text-ink2">
              <FolderPlus className="mx-auto mb-2 h-6 w-6 text-optic/70" />
              <div className="font-semibold text-ink1">明日作战池还是空的</div>
              <p className="mt-1 leading-relaxed text-[11px]">
                在左侧战略象限图、6 策略列表、题材风口或盘后复盘里点「+作战」，系统会自动计算低吸甜区、纪律止损与筹码位置标尺，次日直接同步到「实盘看盘」左侧并自动画线盯盘！
              </p>
            </div>
          ) : (
            researchPool.map((item) => {
              const poolQueue = {
                title: "统一明日作战池",
                items: researchPool.map((x) => ({
                  symbol: x.symbol,
                  name: x.name,
                  tag: x.ai_summary.grade_label || x.ai_grade,
                })),
              };
              const hasAudit = item.audit_t1_close_pct !== null && item.audit_t1_close_pct !== undefined;
              return (
                <div
                  key={item.pool_id}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: item.symbol, name: item.name });
                  }}
                  className="panel-card space-y-2 p-3 text-xs"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span
                          className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${gradeBadgeClass(
                            item.ai_grade
                          )}`}
                        >
                          {item.ai_summary.grade_label || item.ai_grade}
                        </span>
                        <button
                          type="button"
                          onClick={() => handleInspectBattleStock(item, poolQueue)}
                          className="text-sm font-bold text-ink1 hover:text-optic"
                        >
                          {item.name}
                        </button>
                        <span className="font-mono-num text-[10px] text-ink2">{item.code}</span>
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-1 text-[10px]">
                        <span className="rounded bg-subtle px-1.5 py-0.5 text-ink1">{item.pattern_label}</span>
                        <span className="rounded bg-subtle px-1.5 py-0.5 text-ink2">{item.source_tag}</span>
                        {item.alerts_mounted && (
                          <span className="rounded bg-optic/15 px-1.5 py-0.5 font-semibold text-optic">已挂盯盘</span>
                        )}
                      </div>
                    </div>
                    <div className="font-mono-num shrink-0 text-right">
                      <div className="text-sm font-bold text-ink1">{fmtPrice(item.ai_summary.price)}</div>
                      <div className={item.ai_summary.pct_chg >= 0 ? "text-[11px] text-up" : "text-[11px] text-down"}>
                        {fmtPct(item.ai_summary.pct_chg)}
                      </div>
                    </div>
                  </div>

                  {/* One-Chart #5: Price Position Ruler Micro-Visual */}
                  <PriceRulerBar
                    symbol={item.symbol}
                    name={item.name}
                    price={item.ai_summary.price}
                    stopPrice={item.stop_price}
                    strikeLow={item.strike_low}
                    strikeHigh={item.strike_high}
                    targetPrice={item.target_price}
                    ma5={item.ma5 ?? item.ai_summary.ma5}
                    ma10={item.ma10 ?? item.ai_summary.ma10}
                    peakChip={item.peak_chip ?? item.ai_summary.peak_chip}
                  />

                  {/* Auto-Audited Next-Day Verification Result (if available) */}
                  {hasAudit && (
                    <div
                      className={`flex items-center justify-between rounded border px-2 py-1 text-[10.5px] ${
                        (item.audit_t1_close_pct ?? 0) >= 0
                          ? "border-up/35 bg-up/10 text-up"
                          : "border-down/35 bg-down/10 text-down"
                      }`}
                    >
                      <span className="truncate font-medium">{item.audit_note || "次日实盘已验真"}</span>
                      <span className="font-mono-num ml-2 shrink-0 font-bold">
                        T+1 {fmtPct(item.audit_t1_close_pct ?? 0)}
                      </span>
                    </div>
                  )}

                  {/* Plain-Chinese AI Rationale */}
                  <p className="rounded bg-subtle/80 p-2 leading-relaxed text-[11px] text-ink1">
                    {item.ai_summary.why_watch}
                  </p>

                  {/* Pass / Fail Trader Key Points (compact 2 items) */}
                  {item.ai_summary.key_points?.length > 0 && (
                    <div className="space-y-1">
                      {item.ai_summary.key_points.slice(0, 3).map((kp, idx) => (
                        <div key={idx} className="flex items-start gap-1.5 text-[10.5px]">
                          {kp.ok ? (
                            <CheckCircle2 className="mt-0.5 h-3 w-3 shrink-0 text-down" />
                          ) : (
                            <XCircle className="mt-0.5 h-3 w-3 shrink-0 text-up" />
                          )}
                          <div className="leading-snug text-ink2">
                            <b className="text-ink1">{kp.label}：</b>
                            {kp.detail}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}

                  {/* Planned Position % Selector + R:R */}
                  <div className="flex items-center justify-between gap-2 text-[10.5px]">
                    <div className="flex items-center gap-1">
                      <span className="text-ink2">计划仓位</span>
                      {[10, 15, 20, 30].map((p) => (
                        <button
                          key={p}
                          type="button"
                          onClick={() => handleUpdatePlannedPct(item, p)}
                          className={`font-mono-num rounded px-1.5 py-0.5 text-[10px] ${
                            (item.planned_pct ?? 15) === p
                              ? "bg-gold/25 font-bold text-gold"
                              : "bg-subtle text-ink2 hover:text-ink1"
                          }`}
                        >
                          {p}%
                        </button>
                      ))}
                    </div>
                    <span className="font-mono-num text-ink2">
                      盈亏比 <b className="text-ink1">{item.rr_ratio.toFixed(2)}:1</b>
                    </span>
                  </div>

                  {/* One-click Action Row */}
                  <div className="flex flex-wrap items-center justify-between gap-1 border-t border-hairline pt-2 text-[11px]">
                    <div className="flex items-center gap-1">
                      <button
                        type="button"
                        onClick={() => handleInspectBattleStock(item, poolQueue)}
                        className="flex items-center gap-1 rounded bg-subtle px-2 py-1 text-ink1 hover:text-optic"
                      >
                        <LineChart className="h-3 w-3" />
                        带线看K线
                      </button>
                      <button
                        type="button"
                        onClick={() => handleSyncWatchAndAlerts(item)}
                        className="flex items-center gap-1 rounded bg-optic/15 px-2 py-1 font-semibold text-optic hover:bg-optic hover:text-slate-950"
                      >
                        <BellPlus className="h-3 w-3" />
                        <Star className="h-3 w-3" />
                        同步看盘+挂提醒
                      </button>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleDeletePool(item.pool_id, item.name)}
                      title="移出作战池"
                      className="rounded p-1 text-ink2 hover:bg-subtle hover:text-up"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>
      </aside>
      )}
    </div>
  );
}

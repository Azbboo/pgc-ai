"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  BarChart3,
  ChevronDown,
  ChevronUp,
  Grid3X3,
  ListFilter,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import { api } from "@/lib/api";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type {
  EmotionStageKey,
  StrategyArenaSummaryItem,
  StrategyEvolutionPayload,
  StrategyHistoryItem,
  StrategyHistorySummary,
  StrategyId,
  StrategyPerformancePayload,
} from "@/types/terminal";
import { UnderlineTabs } from "@/components/shared/UnderlineTabs";
import { EmotionStrategyMatrix } from "./EmotionStrategyMatrix";
import { StrategyEquityChart } from "./StrategyEquityChart";
import { StrategyEvolutionLabSection } from "./StrategyEvolutionLabSection";
import { EvolutionKpiStrip, FocusedEmotionStrip } from "./StrategyEvolutionOverviewCards";
import { StrategyEvolutionSidebar } from "./StrategyEvolutionSidebar";
import { StrategyHistoryTable } from "./StrategyHistoryTable";
import {
  buildStrategyCategoryMap,
  computeEvolutionKpis,
  filterAndSortLeaderboard,
  type EvolutionGroupFilter,
  type EvolutionSortKey,
  type EvolutionSubTab,
} from "./strategyEvolutionUtils";

interface StrategyEvolutionPanelProps {
  initialFocusStrategy?: StrategyId | null;
  currentEmotionStage?: EmotionStageKey | null;
  arenaStrategies?: StrategyArenaSummaryItem[];
  onEvolutionChanged?: () => void;
}

export function StrategyEvolutionPanel({
  initialFocusStrategy,
  currentEmotionStage,
  arenaStrategies,
  onEvolutionChanged,
}: StrategyEvolutionPanelProps) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const accessToken = useAuthStore((s) => s.accessToken);
  const authUser = useAuthStore((s) => s.authUser);
  const isAdmin = authUser?.role === "admin";

  const selectStock = useTerminalStore((s) => s.selectStock);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [windowDays, setWindowDays] = useState(45);
  const [focusedStrategy, setFocusedStrategy] = useState<string>(initialFocusStrategy || "ALL");
  const [stageFilter, setStageFilter] = useState<string>("ALL");
  const [outcomeFilter, setOutcomeFilter] = useState<"ALL" | "WIN" | "BIG_MEAT" | "NOODLE">("ALL");
  const [subTab, setSubTab] = useState<EvolutionSubTab>("overview");
  const [groupFilter, setGroupFilter] = useState<EvolutionGroupFilter>("all");
  const [sortBy, setSortBy] = useState<EvolutionSortKey>("return");
  const [briefExpanded, setBriefExpanded] = useState(false);
  const [mobileRailOpen, setMobileRailOpen] = useState(false);

  const [perf, setPerf] = useState<StrategyPerformancePayload | null>(null);
  const [evo, setEvo] = useState<StrategyEvolutionPayload | null>(null);
  const [history, setHistory] = useState<StrategyHistoryItem[]>([]);
  const [historySummary, setHistorySummary] = useState<StrategyHistorySummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [runningEvo, setRunningEvo] = useState(false);
  const [actingId, setActingId] = useState<string | null>(null);

  useEffect(() => {
    if (initialFocusStrategy) {
      setFocusedStrategy(initialFocusStrategy);
    }
  }, [initialFocusStrategy]);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const [pRes, eRes, hRes] = await Promise.all([
        api.strategyPerformance(windowDays),
        api.strategyEvolution(),
        api.strategyHistory({
          strategy_id: focusedStrategy,
          stage_key: stageFilter,
          outcome_filter: outcomeFilter,
          days: windowDays,
          limit: 120,
        }),
      ]);
      setPerf(pRes);
      setEvo(eRes);
      setHistory(hRes.items);
      setHistorySummary(hRes.summary ?? null);
    } catch (err) {
      setLoadError(err instanceof Error && err.message ? err.message : "策略验真数据加载失败，请点击重试");
    } finally {
      setLoading(false);
    }
  }, [windowDays, focusedStrategy, stageFilter, outcomeFilter]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const categoryMap = useMemo(
    () => buildStrategyCategoryMap(arenaStrategies),
    [arenaStrategies]
  );

  const kpis = useMemo(
    () => computeEvolutionKpis(perf?.leaderboard ?? [], focusedStrategy),
    [perf?.leaderboard, focusedStrategy]
  );

  const allowedMatrixIds = useMemo(() => {
    if (!perf || groupFilter === "all") return null;
    const rows = filterAndSortLeaderboard(perf.leaderboard, {
      group: groupFilter,
      sortBy,
      categoryMap,
    });
    return new Set(rows.map((r) => r.strategy_id));
  }, [perf, groupFilter, sortBy, categoryMap]);

  const focusedEmotionRow = useMemo(() => {
    if (!perf || focusedStrategy === "ALL") return null;
    return perf.heatmap.find((r) => r.strategy_id === focusedStrategy) ?? null;
  }, [perf, focusedStrategy]);

  const pendingProposalCount = useMemo(
    () => (evo?.proposals ?? []).filter((p) => p.status === "PROPOSED").length,
    [evo?.proposals]
  );

  const handleRunEvolution = async () => {
    if (!isAdmin || runningEvo) return;
    setRunningEvo(true);
    try {
      const res = await api.runStrategyEvolution(
        {
          days: windowDays,
          force_rescan: false,
          hydrate_remote: true,
        },
        accessToken
      );
      setEvo(res.evolution);
      await loadAll();
      onEvolutionChanged?.();
      pushToast({
        title: "选股次日验真与策略进化复盘已完成",
        description: `已刷新 ${res.evolution.history_days} 日历史账本，生成 ${res.evolution.pending_count} 项可验证进化提案`,
        tone: "success",
      });
    } catch (err) {
      pushToast({ title: "验真进化失败", description: String(err), tone: "danger" });
    } finally {
      setRunningEvo(false);
    }
  };

  const handleProposalAction = async (
    proposalId: string,
    action: "adopt" | "shadow" | "dismiss"
  ) => {
    if (!isAdmin) return;
    setActingId(proposalId);
    try {
      const res = await api.actOnEvolutionProposal(proposalId, action, accessToken);
      setEvo(res.evolution);
      await loadAll();
      onEvolutionChanged?.();
      pushToast({ title: res.message, tone: action === "dismiss" ? "info" : "success" });
    } catch (err) {
      pushToast({ title: "操作失败", description: String(err), tone: "danger" });
    } finally {
      setActingId(null);
    }
  };

  const handleRollback = async (versionId: string) => {
    if (!isAdmin) return;
    setActingId(versionId);
    try {
      const res = await api.rollbackStrategyVersion(versionId, accessToken);
      setEvo(res.evolution);
      await loadAll();
      onEvolutionChanged?.();
      pushToast({ title: res.message, tone: "success" });
    } catch (err) {
      pushToast({ title: "切换版本失败", description: String(err), tone: "danger" });
    } finally {
      setActingId(null);
    }
  };

  const handleRetireShadow = async (versionId: string) => {
    if (!isAdmin) return;
    setActingId(versionId);
    try {
      const res = await api.retireStrategyVersion(versionId, accessToken);
      setEvo(res.evolution);
      await loadAll();
      onEvolutionChanged?.();
      pushToast({ title: res.message, tone: "info" });
    } catch (err) {
      pushToast({ title: "淘汰影子版本失败", description: String(err), tone: "danger" });
    } finally {
      setActingId(null);
    }
  };

  const handleSelectStrategy = (sid: string) => {
    setFocusedStrategy(sid);
    if (sid === "ALL") {
      setStageFilter("ALL");
    }
  };

  const handleMatrixDrillDown = (sid: StrategyId, sk: EmotionStageKey) => {
    setFocusedStrategy(sid);
    setStageFilter(sk);
    setSubTab("overview");
  };

  return (
    <div className="flex min-h-0 flex-1 overflow-hidden bg-app text-xs">
      {/* Left Rail: Compact Strategy Leaderboard */}
      <StrategyEvolutionSidebar
        leaderboard={perf?.leaderboard ?? []}
        focusedStrategy={focusedStrategy}
        groupFilter={groupFilter}
        sortBy={sortBy}
        categoryMap={categoryMap}
        mobileOpen={mobileRailOpen}
        onCloseMobile={() => setMobileRailOpen(false)}
        onChangeGroup={setGroupFilter}
        onChangeSort={setSortBy}
        onSelectStrategy={handleSelectStrategy}
      />

      {/* Right Pane: Compact 1-Line Toolbar + 3 Underline Sub-Tabs */}
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        {/* 1-Line Compact Status Toolbar */}
        <div className="shrink-0 border-b border-hairline bg-panel/80 px-3 py-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => setMobileRailOpen(true)}
                className="inline-flex items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[11px] font-medium text-ink1 hover:border-optic lg:hidden"
              >
                <ListFilter className="h-3 w-3 text-optic" />
                策略榜
              </button>

              <span className="truncate text-xs font-bold text-ink1">{kpis.scopeTitle}</span>
              <span className="font-mono-num rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                {kpis.scopeBadge}
              </span>
              {evo?.latest_trade_date && (
                <span className="font-mono-num hidden text-[10.5px] text-ink2 sm:inline">
                  验真至 {evo.latest_trade_date} · 近 {evo.history_days} 交易日
                </span>
              )}
              {evo?.overall_brief && (
                <button
                  type="button"
                  onClick={() => setBriefExpanded((v) => !v)}
                  className="inline-flex items-center gap-0.5 rounded border border-hairline bg-subtle/70 px-1.5 py-0.5 text-[10px] text-ink2 hover:border-optic/50 hover:text-ink1"
                >
                  每日归因简报
                  {briefExpanded ? (
                    <ChevronUp className="h-3 w-3" />
                  ) : (
                    <ChevronDown className="h-3 w-3" />
                  )}
                </button>
              )}
            </div>

            <div className="flex shrink-0 items-center gap-1.5">
              <div className="flex items-center gap-0.5 rounded-md border border-hairline bg-rail p-0.5 text-[10.5px]">
                {[20, 45, 60].map((d) => (
                  <button
                    key={d}
                    type="button"
                    onClick={() => setWindowDays(d)}
                    className={`font-mono-num rounded px-2 py-0.5 font-medium transition-colors ${
                      windowDays === d
                        ? "bg-optic font-bold text-slate-950"
                        : "text-ink2 hover:text-ink1"
                    }`}
                  >
                    近{d}日
                  </button>
                ))}
              </div>

              {isAdmin && (
                <button
                  type="button"
                  disabled={runningEvo}
                  onClick={handleRunEvolution}
                  className="flex items-center gap-1 rounded-md bg-gold px-2.5 py-1 text-[11px] font-bold text-slate-950 hover:opacity-90 disabled:opacity-50"
                >
                  <RefreshCw className={`h-3 w-3 ${runningEvo ? "animate-spin" : ""}`} />
                  {runningEvo ? "验真进化中..." : "立即验真进化"}
                </button>
              )}
            </div>
          </div>

          {briefExpanded && evo?.overall_brief && (
            <div className="mt-2 rounded-md border border-optic/30 bg-rail/80 px-2.5 py-1.5 text-[11px] leading-relaxed text-ink1">
              {evo.overall_brief}
            </div>
          )}
        </div>

        {/* 3 Clean Underline Sub-Tabs */}
        <UnderlineTabs
          size="sm"
          className="shrink-0 bg-rail/60 px-3"
          ariaLabel="策略验真与进化子视图"
          activeKey={subTab}
          onChange={setSubTab}
          items={[
            {
              key: "overview",
              label: "战绩与账单",
              icon: <BarChart3 className="h-3.5 w-3.5" />,
              tone: "optic",
            },
            {
              key: "matrix",
              label: "情绪适配矩阵",
              icon: <Grid3X3 className="h-3.5 w-3.5" />,
              tone: "gold",
            },
            {
              key: "evolution",
              label: "进化与版本",
              icon: <Sparkles className="h-3.5 w-3.5" />,
              badge: pendingProposalCount > 0 ? pendingProposalCount : null,
              tone: "gold",
            },
          ]}
          rightSlot={
            <span className="hidden text-[10px] text-ink2 md:inline">
              每日 15:25 自动核算次日表现与策略归因
            </span>
          }
        />

        {/* Scrollable Content Stage */}
        <div className="flex-1 space-y-3 overflow-y-auto p-3">
          {loadError && !perf ? (
            <div className="panel-card flex flex-col items-center justify-center gap-2 py-14 text-center">
              <AlertTriangle className="h-5 w-5 text-gold" />
              <div className="text-xs font-semibold text-ink1">{loadError}</div>
              <button
                type="button"
                onClick={() => void loadAll()}
                className="rounded-md bg-optic px-3 py-1 text-[11px] font-bold text-slate-950 hover:opacity-90"
              >
                重新加载
              </button>
            </div>
          ) : loading && !perf ? (
            <div className="py-16 text-center text-xs text-ink2">
              正在核算全市场策略 T+1 / T+3 / T+5 实盘表现与 100 万模拟仓净值...
            </div>
          ) : subTab === "overview" ? (
            <>
              <EvolutionKpiStrip kpis={kpis} />

              {perf && (
                <StrategyEquityChart
                  data={perf}
                  opticTheme={opticTheme}
                  focusedStrategyId={focusedStrategy === "ALL" ? null : focusedStrategy}
                />
              )}

              {focusedEmotionRow && (
                <FocusedEmotionStrip
                  strategyName={focusedEmotionRow.strategy_name}
                  cells={focusedEmotionRow.cells}
                  stageFilter={stageFilter}
                  currentEmotionStage={currentEmotionStage}
                  onSelectStage={setStageFilter}
                />
              )}

              <StrategyHistoryTable
                history={history}
                historySummary={historySummary}
                perf={perf}
                focusedStrategy={focusedStrategy}
                stageFilter={stageFilter}
                outcomeFilter={outcomeFilter}
                onChangeOutcomeFilter={setOutcomeFilter}
                onClearStageFilter={() => setStageFilter("ALL")}
                onClearAllFilters={() => {
                  setFocusedStrategy("ALL");
                  setStageFilter("ALL");
                  setOutcomeFilter("ALL");
                }}
                onSelectStock={selectStock}
                onContextMenu={openStockContextMenu}
              />
            </>
          ) : subTab === "matrix" ? (
            perf && (
              <EmotionStrategyMatrix
                data={perf}
                activeStrategyFilter={focusedStrategy}
                activeStageFilter={stageFilter}
                currentStageKey={currentEmotionStage}
                allowedStrategyIds={allowedMatrixIds}
                onSelectCell={handleMatrixDrillDown}
              />
            )
          ) : (
            evo && (
              <StrategyEvolutionLabSection
                evo={evo}
                focusedStrategy={focusedStrategy}
                isAdmin={isAdmin}
                actingId={actingId}
                onClearFocus={() => setFocusedStrategy("ALL")}
                onProposalAction={handleProposalAction}
                onRollback={handleRollback}
                onRetireShadow={handleRetireShadow}
              />
            )
          )}
        </div>
      </div>
    </div>
  );
}

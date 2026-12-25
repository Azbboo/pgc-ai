"use client";

import { InfoTip } from "@/components/shared/InfoTip";

import { FetchingBar } from "@/components/shared/FetchingBar";
import { useSheetField } from "@/hooks/useSheetField";

import { useCandidatePage } from "./useCandidatePage";

import { useStudy } from "@/hooks/useStudy";
import { lazy, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { DiscoveryDay, InvalidDay } from "@/components/theme/DiscoveryDay";
import { dayIsValid, readScreen, replayStock, setFilters, withFilters } from "@/components/theme/discoveryRoute";
import { ScreenerSectorBar } from "./ScreenerSectorBar";
import { useIntradayTimeline } from "./useIntradayTimeline";
import { IntradayTimelineView } from "./IntradayTimelineView";
import { FadedSignalsSection } from "./FadedSignalsSection";
import { ChartSkeleton, TableRowsSkeleton } from "@/components/shared/SkeletonLoader";
import { api } from "@/lib/api";
import { safeNum } from "@/lib/formatters";
import { useNarrowScreen } from "@/hooks/useNarrowScreen";
import { useRanking } from "./useRanking";
import { useScreenerArena } from "./useScreenerArena";

import { useAuthStore, useTerminalStore, type QuickViewQueueContext } from "@/stores/useTerminalStore";
import type { StrategyArenaSelectionId, StrategyId } from "@/types/terminal";
import { CandidateScopeBar, NoQualifiedCandidates } from "./CandidateScopeBar";
import { selectCandidates, type CandidateScope } from "./candidateSelection";
import { usePoolLayout } from "./usePoolLayout";
import { effectiveDisplayMode, PoolToggle, ScreenerModeBar, type RadarDisplayMode } from "./ScreenerModeBar";
import { useBattlePlanActions } from "./useBattlePlanActions";
import { isMorningAuctionFocusWindow } from "@/lib/screenerQueries";
import { CallAuctionWorkspace } from "./CallAuctionWorkspace";
import { FirstBoardLiveStrip } from "./FirstBoardLiveStrip";
import { ResearchPoolSidebar } from "./ResearchPoolSidebar";
import { ScreenerQuadrantChart } from "./ScreenerQuadrantChart";
import { ScreenerResultsTable, type ScreenerSortCol } from "./ScreenerResultsTable";
import { clusterItems, EmptyCluster, findCluster, StrategyClusterStrip } from "./StrategyClusterStrip";
import { StrategyBriefBar } from "./StrategyBriefBar";
import { StrategyNavSidebar } from "./StrategyNavSidebar";
import { StrategyPlaybookDrawer } from "./StrategyPlaybookDrawer";

const StrategyEvolutionPanel = lazy(() =>
  import("./StrategyEvolutionPanel").then((m) => ({ default: m.StrategyEvolutionPanel }))
);

export function StockScreenerWorkspace() {
  const params = useSearchParams();
  const [morning] = useState(isMorningAuctionFocusWindow);
  const flight = useTerminalStore((s) => s.navMode === "flight");
  // The deck has a direct auction link. Its unqualified strategy link always means radar.
  const config = readScreen(params, !flight && morning);
  if ([config.day, config.origin].some((d) => d && !dayIsValid(d))) {
    return <InvalidDay reset={() => setFilters({ day: null, observed: null, cluster: null })} />;
  }
  return <StockScreen config={config} flight={flight} />;
}

function StockScreen({ config, flight }: { config: ReturnType<typeof readScreen>; flight: boolean }) {
  const router = useRouter();
  const study = useStudy();
  const accessToken = useAuthStore((s) => s.accessToken);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const openDualCompare = useTerminalStore((s) => s.openDualCompare);
  const openDrillModal = useTerminalStore((s) => s.openDrillModal);
  const researchPool = useTerminalStore((s) => s.researchPool);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);

  const { mode, selectionId, scope, sortCol, sortAsc, day, origin, drillSector } = config;
  const narrow = useNarrowScreen();
  const historical = Boolean(day && mode !== "evolution");
  const displayMode = effectiveDisplayMode(config.displayMode, historical, narrow);
  const showTimeline = displayMode === "timeline";
  const timeline = useIntradayTimeline(config);
  const setDisplayMode = (display: RadarDisplayMode) => setFilters({ display, mode: "radar" });
  const setSelectionId = (scene: StrategyArenaSelectionId) => setFilters({ scene, mode: "radar" });
  const changeDate = (day: string) => setFilters({ day, observed: null, cluster: null, mode });
  const [navCollapsed, setNavCollapsed] = useSheetField("screen-compact-nav", false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const { poolCollapsed, togglePool, handleModeChange } = usePoolLayout(mode, historical);
  const poolToggle = flight && !historical && (
    <PoolToggle poolCollapsed={poolCollapsed} poolCount={researchPool.length} onTogglePool={togglePool} />
  );
  const [playbookOpen, setPlaybookOpen] = useState(false);

  const [selectedSyms, setSelectedSyms] = useState<string[]>([]);
  const { arena, changing, arenaError, loading, refreshing, fetchArena } = useScreenerArena(
    selectionId,
    drillSector,
    mode,
    setSelectedSyms,
    mode === "evolution" ? "" : day,
    origin
  );

  const handleClearDrillSector = () =>
    setFilters({
      sector: null,
      cluster: null,
      level: null,
      name: null,
      observed: null,
      scene: selectionId,
      mode: "radar",
    });
  const manualSort = config.manualSort;
  const toggleSortCol = (sort: ScreenerSortCol) => {
    setFilters({ sort, direction: manualSort && sortCol === sort && !sortAsc ? "asc" : null });
  };

  const fetchPool = useCallback(() => {
    if (!accessToken || historical) return;
    const previous = useTerminalStore.getState().researchPool;
    api
      .getResearchPool(accessToken)
      .then((res) => {
        if (useAuthStore.getState().accessToken === accessToken && useTerminalStore.getState().researchPool === previous) {
          setResearchPool(res);
        }
      })
      .catch(() => {});
  }, [accessToken, setResearchPool, historical]);

  useEffect(() => {
    fetchPool();
  }, [fetchPool]);

  const toggleSelect = (sym: string) => {
    setSelectedSyms((prev) => (prev.includes(sym) ? prev.filter((x) => x !== sym) : [...prev, sym]));
  };

  const displayedId = arena?.selected_strategy.strategy_id ?? selectionId;
  const activeStrategySummary =
    displayedId === "resonance" ? null : (arena?.strategies.find((s) => s.strategy_id === displayedId) ?? null);

  const evolutionFocusStrategy: StrategyId | null =
    selectionId === "resonance" || selectionId === "opportunities" ? null : selectionId;

  const {
    analyzing,
    reanalyzing,
    auditingPool,
    handleAddToBattlePlan,
    handleAuditPool,
    handleReanalyze,
    handleInspectBattleStock,
    handleUpdatePlannedPct,
    handleSyncWatchAndAlerts,
    handleTransitionPool,
    handleDeletePool,
  } = useBattlePlanActions(arena, displayedId, setSelectedSyms);

  const inPoolSet = new Set(historical ? [] : researchPool.map((p) => p.symbol));
  const signalActions = {
    inPoolSet, analyzing, onAddBattlePlan: handleAddToBattlePlan,
    onSelectStock: (symbol: string) => historical ? router.push(replayStock(symbol, day)) : selectStock(symbol, true),
  };
  const faded = !historical && (displayMode === "table" || displayMode === "split") ? arena?.intraday_faded_items : null;

  const ranking = useRanking(mode === "radar" && !historical, manualSort, () => {
    if (manualSort) setFilters({ sort: null, direction: null });
  });
  const candidates = useMemo(
    () =>
      selectCandidates(arena?.items ?? [], {
        blocked: Boolean(arena?.emotion.stage_blocked || activeStrategySummary?.stage_blocked),
        demoted: Boolean(activeStrategySummary?.is_observation_demoted),
        protection: arena?.emotion.protection,
        preferredStage: Boolean(arena && arena.selected_strategy.best_stages.includes(arena.emotion.stage_key)),
        stageLabel: arena?.emotion.stage_label ?? "",
        interests: ranking.interests,
      }),
    [arena, activeStrategySummary, ranking.interests]
  );

  const clusters = mode === "radar" && !showTimeline ? arena?.strategy_clusters : undefined;
  const activeCluster = findCluster(clusters, config.cluster);
  const items = useMemo(() => {
    const copy = clusterItems(candidates[scope], activeCluster);
    if (!manualSort) return copy;
    copy.sort((a, b) => {
      const va = a[sortCol],
        vb = b[sortCol];
      if (!Number.isFinite(va) || !Number.isFinite(vb)) return Number(Number.isFinite(vb)) - Number(Number.isFinite(va));
      return sortAsc ? va - vb : vb - va;
    });
    return copy;
  }, [candidates, scope, sortCol, sortAsc, manualSort, activeCluster]);

  const listKey = [displayedId, scope, activeCluster?.cluster_code, arena?.trade_date, drillSector?.code, sortCol, manualSort, sortAsc].join("/");
  const { slice, paging, resultsRef, kolBadges } = useCandidatePage(
    items,
    showTimeline ? ["timeline", selectionId, day, drillSector?.code, drillSector?.level].join("/") : listKey,
    narrow,
    mode === "radar",
    !historical && !showTimeline && displayMode !== "chart" && !changing && mode === "radar",
    accessToken
  );

  const visibleSelections = selectedSyms.filter((sym) => items.some((row) => row.symbol === sym));
  const changeScope = (next: CandidateScope) => {
    setFilters({ scope: next });
    setSelectedSyms((current) => current.filter((sym) => candidates[next].some((row) => row.symbol === sym)));
  };

  const arenaQueue: QuickViewQueueContext = {
    title: arena?.selected_strategy.name || "策略选股",
    items: items.map((x) => ({
      symbol: x.symbol,
      name: x.name,
      tag: `${x.grade}级 · ${x.signal_tag}`,
    })),
  };

  const listFirst = displayedId === "opportunities" && displayMode === "split" && items.length <= 5;
  const chart = !historical && (displayMode === "split" || displayMode === "chart") && arena && (
    <div className={displayMode === "split" ? "hidden sm:block" : ""}>
      <ScreenerQuadrantChart
        key={displayedId + scope}
        items={items}
        quadrant={arena.selected_strategy.quadrant}
        strategyName={arena.selected_strategy.name}
        opticTheme={opticTheme}
        inPoolSet={inPoolSet}
        tall={displayMode === "chart"}
        onSelectStock={(sym) => selectStock(sym, true, arenaQueue)}
        onAddBattlePlan={(sym) => void handleAddToBattlePlan([sym])}
      />
    </div>
  );

  return (
    <div className="pgc-screen flex flex-col bg-app lg:h-full lg:min-h-0 lg:flex-row lg:overflow-hidden">
      <section className="relative flex min-w-0 flex-1 flex-col overflow-hidden">
        <FetchingBar active={mode === "radar" && (refreshing || loading || timeline.fetching)} />
        <ScreenerModeBar
          mode={mode}
          displayMode={displayMode}
          arena={historical ? null : arena}
          historical={historical}
          dayControl={mode === "radar" && <DiscoveryDay day={day} asOf={arena?.trade_date || origin} change={changeDate} />}
          loading={loading}
          refreshing={refreshing || timeline.fetching}
          poolCollapsed={poolCollapsed}
          poolCount={historical ? 0 : researchPool.length}
          handleModeChange={handleModeChange}
          setDisplayMode={setDisplayMode}
          onTogglePool={togglePool}
          onRefresh={() => {
            fetchArena();
            if (showTimeline) void timeline.refetchTimeline();
          }}
        />

        {mode === "auction" ? (
          <CallAuctionWorkspace
            poolToggle={poolToggle}
            selectedDate={day}
            setSelectedDate={changeDate}
            onSelectStock={(sym) => selectStock(sym, true)}
            onAddToPool={(sym, stratLabel) => void handleAddToBattlePlan([sym], stratLabel, "auction_hunter")}
          />
        ) : mode === "evolution" ? (
          <StrategyEvolutionPanel
            asOf={day || undefined}
            poolToggle={poolToggle}
            initialFocusStrategy={evolutionFocusStrategy}
            currentEmotionStage={arena?.emotion?.stage_key ?? null}
            arenaStrategies={arena?.strategies}
            onEvolutionChanged={fetchPool}
          />
        ) : (
          <div className="pgc-section-row flex min-h-0 flex-1 overflow-hidden">
            {!historical && (!navCollapsed || mobileNavOpen) && (
              <StrategyNavSidebar
                loading={!arena && !arenaError}
                strategies={arena?.strategies ?? []}
                categories={arena?.categories}
                resonanceSummary={arena?.resonance_summary}
                selectedId={changing ? selectionId : displayedId}
                mobileOpen={mobileNavOpen}
                onCloseMobile={() => setMobileNavOpen(false)}
                onCollapseDesktop={() => setNavCollapsed(true)}
                onSelect={(id) => setSelectionId(id)}
              />
            )}

            <div inert={changing && !showTimeline} className="pgc-surface flex min-w-0 flex-1 flex-col overflow-hidden">
              {!showTimeline && arena && (
                <CandidateScopeBar
                  arena={arena}
                  selection={candidates}
                  historical={historical}
                  displayed={items}
                  scope={scope}
                  onChange={changeScope}
                  onScene={setSelectionId}
                />
              )}

              {historical && (
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-rail/60 px-3 py-1.5 text-[11px] text-ink2">
                  <span className="inline-flex items-center">
                    {showTimeline ? "盘中回看" : arena?.basis === "archived" ? "当日收盘留档" : "缺少留档 · 规则重算"}
                    <InfoTip label="回看口径" content={showTimeline ? "次日表现仅供复盘。" : "仅使用截至当日的行情。"} />
                  </span>
                  <Link
                    className="text-optic"
                    href={withFilters("/theme", { day, sector: drillSector?.code, level: drillSector?.level })}
                  >
                    当日板块
                  </Link>
                </div>
              )}
              {!showTimeline && !historical && arena && (
                <StrategyBriefBar
                  arena={arena}
                  selectionId={displayedId}
                  activeSummary={activeStrategySummary}
                  ranking={ranking.control}
                  selectedCount={visibleSelections.length}
                  onStudy={() =>
                    study({
                      symbols: visibleSelections,
                      focus: visibleSelections[0],
                      source: "策略选股 · " + arena.trade_date,
                      period: "日线",
                      toDay: arena.live_status?.is_live ? undefined : arena.trade_date,
                      question: "逐只比较涨跌、资金和行业强弱，找出与候选逻辑相悖的证据。",
                      excerpt: arena.selected_strategy.tagline,
                      intent: "deep",
                    })
                  }
                  analyzing={analyzing}
                  navCollapsed={navCollapsed}
                  onExpandNav={() => setNavCollapsed(false)}
                  onOpenMobileNav={() => setMobileNavOpen(true)}
                  onOpenPlaybook={() => setPlaybookOpen(true)}
                  onGoEvolution={() => handleModeChange("evolution")}
                  onBatchAdd={() => void handleAddToBattlePlan(visibleSelections)}
                />
              )}

              {!showTimeline && !historical && arena && (displayedId === "first_board" || arena.live_status?.is_live) && (
                <div className="shrink-0 px-3 py-1.5">
                  <FirstBoardLiveStrip
                    strategyId={displayedId}
                    tradeDate={arena.trade_date}
                    liveStatus={arena.live_status}
                    brokenAlerts={arena.broken_alerts}
                    onSelectStock={(sym) => selectStock(sym, true, arenaQueue)}
                  />
                </div>
              )}

              {!!clusters?.length && <StrategyClusterStrip clusters={clusters} active={activeCluster} day={day} />}

              {drillSector && (
                <ScreenerSectorBar drillSector={drillSector} onClear={handleClearDrillSector}
                  scope={showTimeline ? (timeline.changing ? null : timeline.payload?.sector_scope) : arena?.sector_scope} />
              )}

              {!showTimeline && arenaError && arena && (
                <span role="status" className="px-3 py-1 text-xs text-gold">
                  更新失败，沿用上次结果
                </span>
              )}
              <div ref={resultsRef} className="min-h-0 flex-1 space-y-2 overflow-y-auto px-2 pb-2 pt-1">
                {showTimeline ? (
                  <IntradayTimelineView
                    timeline={timeline} actions={signalActions} historical={historical}
                    selectionId={selectionId} strategies={arena?.strategies ?? []}
                    onScene={setSelectionId} onTable={() => setDisplayMode("table")}
                    navCollapsed={navCollapsed} onExpandNav={() => setNavCollapsed(false)}
                    onOpenMobileNav={() => setMobileNavOpen(true)}
                  />
                ) : arenaError && !arena ? (
                  <div className="mx-auto max-w-md rounded-subtle border border-statusDanger/35 bg-statusDanger/10 p-4 text-center text-xs text-statusDanger">
                    <div className="font-mono-num tabular-nums font-semibold">{arenaError}</div>
                    {!day && origin && (
                      <button type="button" className="desk-button text-optic" onClick={() => changeDate(origin)}>
                        回看 <time className="font-mono-num tabular-nums">{origin}</time>
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={fetchArena}
                      className="mt-3 rounded-subtle border border-statusDanger/50 px-3 py-1 font-semibold hover:bg-statusDanger hover:text-white"
                    >
                      重新加载
                    </button>
                  </div>
                ) : loading && !arena ? (
                  <div className="space-y-3">
                    <ChartSkeleton heightClass="h-[260px]" label="正在读取当日候选与已有验真记录…" />
                    <TableRowsSkeleton rows={6} cols={5} />
                  </div>
                ) : activeCluster && !items.length && candidates[scope].length > 0 ? (
                  <EmptyCluster cluster={activeCluster} opportunities={displayedId === "opportunities"} />
                ) : arena && !items.length ? (
                  <NoQualifiedCandidates
                    arena={arena}
                    triggeredToday={faded?.length ? Math.max(faded.length, safeNum(arena.intraday_timeline_meta?.total_triggered)) : undefined}
                    onScene={setSelectionId}
                    selection={candidates}
                    scope={scope}
                    onReset={() => {
                      changeScope("all");
                      setDisplayMode("table");
                    }}
                  />
                ) : (
                  <>
                    {!listFirst && chart}
                    {arena && (displayMode === "split" || displayMode === "table") && (
                      <div id="screener-rows" className="scroll-mt-12">
                        {paging}
                        <ScreenerResultsTable
                          items={slice}
                          selectedSyms={visibleSelections}
                          day={arena.trade_date}
                          historical={historical}
                          sector={arena.sector_scope}
                          inPoolSet={inPoolSet}
                          analyzing={analyzing}
                          sortCol={manualSort ? sortCol : null}
                          sortAsc={sortAsc}
                          arenaQueue={arenaQueue}
                          kolBadges={historical ? undefined : kolBadges}
                          evaluations={candidates.evaluations}
                          onToggleSort={toggleSortCol}
                          onToggleSelect={toggleSelect}
                          onSelectStock={historical ? (symbol) => router.push(replayStock(symbol, day)) : selectStock}
                          onOpenContextMenu={openStockContextMenu}
                          onOpenDualCompare={openDualCompare}
                          onOpenDrill={(symbol) => openDrillModal({ symbol, mode: "target" })}
                          onAddBattlePlan={(syms) => void handleAddToBattlePlan(syms)}
                        />
                        {narrow && paging}
                      </div>
                    )}
                  </>
                )}
                {faded && faded.length > 0 && (
                  <FadedSignalsSection key={displayedId + arena?.trade_date} items={faded} actions={signalActions}
                    aggregate={selectionId === "opportunities" || selectionId === "resonance"}
                    onTimeline={() => setDisplayMode("timeline")} />
                )}
                {listFirst && items.length > 0 && chart}
              </div>
            </div>
          </div>
        )}
      </section>

      {!historical && !poolCollapsed && (
        <ResearchPoolSidebar
          researchPool={researchPool}
          positionCapPct={arena?.stage_verified === false ? null : (arena?.emotion.position_cap_pct ?? null)}
          auditingPool={auditingPool}
          reanalyzing={reanalyzing}
          onAuditPool={() => void handleAuditPool()}
          onReanalyze={() => void handleReanalyze()}
          onInspectStock={handleInspectBattleStock}
          onUpdatePlannedPct={(item, pct) => void handleUpdatePlannedPct(item, pct)}
          onSyncWatchAndAlerts={(item) => void handleSyncWatchAndAlerts(item)}
          onTransitionPool={handleTransitionPool}
          onDeletePool={handleDeletePool}
          onOpenContextMenu={openStockContextMenu}
        />
      )}

      {!historical && arena && (
        <StrategyPlaybookDrawer
          open={playbookOpen && !changing}
          arena={arena}
          activeSummary={activeStrategySummary}
          onClose={() => setPlaybookOpen(false)}
          onGoEvolution={() => handleModeChange("evolution")}
        />
      )}
    </div>
  );
}

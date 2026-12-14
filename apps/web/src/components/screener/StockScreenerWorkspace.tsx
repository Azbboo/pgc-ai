"use client";

import { useSheetField } from "@/hooks/useSheetField";

import { useScrollPlace } from "@/hooks/useScrollPlace";

import {useStudy} from "@/hooks/useStudy";
import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { DiscoveryDay, InvalidDay } from "@/components/theme/DiscoveryDay";
import { dayIsValid, readScreen, replayStock, setFilters, withFilters } from "@/components/theme/discoveryRoute";
import { X } from "lucide-react";
import { ChartSkeleton, TableRowsSkeleton } from "@/components/shared/SkeletonLoader";
import { api } from "@/lib/api";
import { useNarrowScreen } from "@/hooks/useNarrowScreen";
import { useRanking } from "./useRanking";
import { useScreenerArena } from "./useScreenerArena";
import { kolApi } from "@/lib/kolApi";
import {
  useAuthStore,
  useTerminalStore,
  type QuickViewQueueContext,
} from "@/stores/useTerminalStore";
import type {
  KolBatchBadgeItem,
  StrategyArenaSelectionId,
  StrategyId,
} from "@/types/terminal";
import { CandidateScopeBar, NoQualifiedCandidates } from "./CandidateScopeBar";
import { selectCandidates, type CandidateScope } from "./candidateSelection";
import { ScreenerModeBar, type ScreenerWorkspaceMode, type RadarDisplayMode } from "./ScreenerModeBar";
import { useBattlePlanActions } from "./useBattlePlanActions";
import { cnSession } from "@/lib/domesticSession";
import { CallAuctionWorkspace } from "./CallAuctionWorkspace";
import { FirstBoardLiveStrip } from "./FirstBoardLiveStrip";
import { ResearchPoolSidebar } from "./ResearchPoolSidebar";
import { ScreenerQuadrantChart } from "./ScreenerQuadrantChart";
import { ScreenerResultsTable, type ScreenerSortCol } from "./ScreenerResultsTable";
import { StrategyBriefBar } from "./StrategyBriefBar";
import { StrategyNavSidebar } from "./StrategyNavSidebar";
import { StrategyPlaybookDrawer } from "./StrategyPlaybookDrawer";

const StrategyEvolutionPanel = dynamic(
  () => import("./StrategyEvolutionPanel").then((m) => m.StrategyEvolutionPanel),
  { ssr: false }
);

function isMorningAuctionFocusWindow(): boolean {
  const {state,minute} = cnSession(new Date());
  return state==="trading" && minute >= 510 && minute <= 600;
}

export function StockScreenerWorkspace() {
  const params = useSearchParams();
  const [morning] = useState(isMorningAuctionFocusWindow);
  const config = readScreen(params, morning);
  if ([config.day, config.origin].some(d => d && !dayIsValid(d))) {
    return <InvalidDay reset={() => setFilters({day:null, observed:null})}/>;
  }
  return <StockScreen config={config}/>;
}

function StockScreen({ config }: {config: ReturnType<typeof readScreen>}) {
  const router = useRouter();
  const study=useStudy();
  const accessToken = useAuthStore((s) => s.accessToken);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const openDualCompare = useTerminalStore((s) => s.openDualCompare);
  const openDrillModal = useTerminalStore((s) => s.openDrillModal);
  const researchPool = useTerminalStore((s) => s.researchPool);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);

  const {mode, selectionId, scope, sortCol, sortAsc, day, origin, drillSector} = config;
  const narrow = useNarrowScreen();
  const displayMode = narrow && config.displayMode === "split" ? "table" : config.displayMode;
  const historical = Boolean(day && mode !== "evolution");
  const setDisplayMode = (display: RadarDisplayMode) => setFilters({display});
  const setSelectionId = (scene: StrategyArenaSelectionId) => setFilters({scene, mode:"radar"});
  const changeDate = (day: string) => setFilters({day, observed:null, mode});
  const [navCollapsed, setNavCollapsed] = useSheetField("screen-compact-nav", false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const showQueue = useSearchParams().get("pool") === "check" && !historical;
  const [poolCollapsed, setPoolCollapsed] = useState(!showQueue && (mode !== "radar" || researchPool.length === 0));
  useEffect(() => {
    if (!showQueue) return;
    setPoolCollapsed(false);
    if (window.innerWidth >= 1024) return;
    const frame=window.requestAnimationFrame(()=>document.getElementById("screen-pool")?.scrollIntoView({block:"start"}));
    return ()=>window.cancelAnimationFrame(frame);
  }, [showQueue]);
  const preWidePoolCollapsedRef = useRef<boolean | null>(
    mode !== "radar" ? false : null
  );
  const [playbookOpen, setPlaybookOpen] = useState(false);

  const handleModeChange = useCallback(
    (nextMode: ScreenerWorkspaceMode) => {
      const curIsWide = mode === "evolution" || mode === "auction";
      const nextIsWide = nextMode === "evolution" || nextMode === "auction";
      if (nextIsWide && !curIsWide) {
        preWidePoolCollapsedRef.current = poolCollapsed;
        setPoolCollapsed(true);
      } else if (!nextIsWide && curIsWide) {
        if (preWidePoolCollapsedRef.current !== null) {
          setPoolCollapsed(preWidePoolCollapsedRef.current);
          preWidePoolCollapsedRef.current = null;
        }
      }
      setFilters({mode:nextMode});
    },
    [mode, poolCollapsed]
  );

  const [selectedSyms, setSelectedSyms] = useState<string[]>([]);
  const { arena, snapshot, arenaError, loading, refreshing, fetchArena } = useScreenerArena(
    selectionId, drillSector, mode, setSelectedSyms, mode === "evolution" ? "" : day, origin
  );

  const handleClearDrillSector = () => setFilters({
    sector:null, level:null, name:null, observed:null, scene:selectionId, mode:"radar",
  });
  const manualSort = config.manualSort;
  const toggleSortCol = (sort: ScreenerSortCol) => {
    setFilters({sort, direction:manualSort && sortCol === sort && !sortAsc ? "asc" : null});
  };

  const fetchPool = useCallback(() => {
    if (!accessToken || historical) return;
    api
      .getResearchPool(accessToken)
      .then((res) => { if (useAuthStore.getState().accessToken === accessToken) setResearchPool(res); })
      .catch(() => {});
  }, [accessToken, setResearchPool, historical]);

  useEffect(() => {
    fetchPool();
  }, [fetchPool]);

  const toggleSelect = (sym: string) => {
    setSelectedSyms((prev) =>
      prev.includes(sym) ? prev.filter((x) => x !== sym) : [...prev, sym]
    );
  };

  const activeStrategySummary =
    selectionId === "resonance"
      ? null
      : (arena?.strategies.find((s) => s.strategy_id === selectionId) ?? null);

  const evolutionFocusStrategy: StrategyId | null =
    selectionId === "resonance" || selectionId === "opportunities" ? null : selectionId;

  const {
    analyzing, reanalyzing, auditingPool,
    handleAddToBattlePlan, handleAuditPool, handleReanalyze, handleInspectBattleStock,
    handleUpdatePlannedPct, handleSyncWatchAndAlerts, handleTransitionPool, handleDeletePool,
  } = useBattlePlanActions(arena, selectionId, setSelectedSyms);

  const inPoolSet = new Set(historical ? [] : researchPool.map((p) => p.symbol));

  const ranking = useRanking(mode==="radar" && !historical, manualSort, ()=>{
    if (manualSort) setFilters({sort:null,direction:null});
  });
  const candidates = useMemo(() => selectCandidates(arena?.items ?? [], {
    blocked: Boolean(arena?.emotion.stage_blocked || activeStrategySummary?.stage_blocked),
    demoted: Boolean(activeStrategySummary?.is_observation_demoted),
    protection: arena?.emotion.protection,
    preferredStage: Boolean(arena && arena.selected_strategy.best_stages.includes(arena.emotion.stage_key)),
    stageLabel: arena?.emotion.stage_label ?? "",
    interests: ranking.interests,
  }), [arena, activeStrategySummary, ranking.interests]);

  const items = useMemo(() => {
    const copy = [...candidates[scope]];
    if (!manualSort) return copy;
    copy.sort((a, b) => {
      const va = a[sortCol], vb = b[sortCol];
      if (!Number.isFinite(va) || !Number.isFinite(vb)) return Number(Number.isFinite(vb)) - Number(Number.isFinite(va));
      return sortAsc ? va - vb : vb - va;
    });
    return copy;
  }, [candidates, scope, sortCol, sortAsc, manualSort]);

  const listKey = [selectionId,scope,arena?.trade_date,drillSector?.code,sortCol,manualSort,sortAsc].join("/");
  const [page,setPage]=useSheetField("screen-page",{key:"",index:0});
  const {element:resultsRef}=useScrollPlace(mode==="radar"?"screener/"+listKey:"");
  const pageSize = narrow ? 10 : 25;
  const pageCount = Math.ceil(items.length / pageSize);
  const current = page.key===listKey ? Math.max(0,Math.min(page.index,pageCount-1)) : 0;
  const slice = items.slice(current*pageSize,(current+1)*pageSize);
  const paging = pageCount>1 && <nav aria-label="候选分页" className="flex flex-wrap items-center justify-between gap-1 rounded-xl bg-subtle px-2 py-1 text-[11px] text-ink2">
    <span className="font-mono-num">{current*pageSize+1}–{current*pageSize+slice.length} / {items.length} 只</span>
    <div className="flex items-center gap-1">
      <button type="button" className="desk-button" disabled={!current} onClick={()=>goPage(current-1)}>上一页</button>
      <select aria-label="候选页码" className="font-mono-num rounded-md bg-panel px-2 py-1" value={current}
        onChange={e=>goPage(Number(e.target.value))}>
        {Array.from({length:pageCount},(_,i)=><option value={i} key={i}>{i+1} / {pageCount}</option>)}
      </select>
      <button type="button" className="desk-button" disabled={current+1>=pageCount} onClick={()=>goPage(current+1)}>下一页</button>
    </div>
  </nav>;
  function goPage(index:number) {
    setPage({key:listKey,index});
    window.requestAnimationFrame(()=>document.getElementById("screener-rows")?.scrollIntoView({block:"start"}));
  }

  const visibleSelections = selectedSyms.filter(sym => items.some(row => row.symbol === sym));
  const changeScope = (next: CandidateScope) => {
    setFilters({scope:next});
    setSelectedSyms(current => current.filter(sym => candidates[next].some(row => row.symbol === sym)));
  };

  const arenaQueue: QuickViewQueueContext = {
    title: arena?.selected_strategy.name || "策略选股",
    items: items.map((x) => ({
      symbol: x.symbol,
      name: x.name,
      tag: `${x.grade}级 · ${x.signal_tag}`,
    })),
  };

  const [kolBadges, setKolBadges] = useState<Record<string, KolBatchBadgeItem>>({});
  const itemSymbolsKey = historical || displayMode==="chart" ? "" : slice.map(x=>x.symbol).join(",");

  useEffect(() => {
    if (!itemSymbolsKey) {
      setKolBadges({});
      return;
    }
    let cancelled = false;
    kolApi
      .batchStockBadges(itemSymbolsKey.split(","), 7, accessToken)
      .then((res) => {
        if (!cancelled) setKolBadges(res.badges || {});
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [itemSymbolsKey, accessToken]);

  const listFirst = selectionId==="opportunities" && displayMode==="split" && items.length<=5;
  const chart = !historical && (displayMode === "split" || displayMode === "chart") && arena && (
                      <div className={displayMode === "split" ? "hidden sm:block" : ""}>
                      <ScreenerQuadrantChart
                        key={selectionId + scope}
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
      <section className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <ScreenerModeBar
          mode={mode} displayMode={displayMode} arena={historical ? null : arena}
          historical={historical}
          dayControl={mode === "radar" && <DiscoveryDay day={day} asOf={arena?.trade_date || origin} change={changeDate}/>}
          loading={loading} refreshing={refreshing}
          poolCollapsed={poolCollapsed} poolCount={historical ? 0 : researchPool.length}
          handleModeChange={handleModeChange} setDisplayMode={setDisplayMode}
          onTogglePool={() => {
            setPoolCollapsed(c => !c);
            if (poolCollapsed && window.innerWidth < 1024) {
              window.requestAnimationFrame(()=>document.getElementById("screen-pool")?.scrollIntoView({block:"start"}));
            }
          }}
          onRefresh={() => fetchArena({ silent: true, refresh: true })}
        />

        {mode === "auction" ? (
          <CallAuctionWorkspace
            key={day} selectedDate={day} setSelectedDate={changeDate}
            onSelectStock={(sym) => selectStock(sym, true)}
            onAddToPool={(sym, stratLabel) =>
              void handleAddToBattlePlan([sym], stratLabel, "auction_hunter")
            }
          />
        ) : mode === "evolution" ? (
          <StrategyEvolutionPanel
            initialFocusStrategy={evolutionFocusStrategy}
            currentEmotionStage={arena?.emotion?.stage_key ?? null}
            arenaStrategies={arena?.strategies}
            onEvolutionChanged={() => {
              fetchArena();
              fetchPool();
            }}
          />
        ) : (
          <div className="pgc-section-row flex min-h-0 flex-1 overflow-hidden">
            {!historical && (!navCollapsed || mobileNavOpen) && (
              <StrategyNavSidebar
                loading={!snapshot && !arenaError}
                strategies={snapshot?.strategies ?? []}
                categories={snapshot?.categories}
                resonanceSummary={snapshot?.resonance_summary}
                selectedId={selectionId}
                mobileOpen={mobileNavOpen}
                onCloseMobile={() => setMobileNavOpen(false)}
                onCollapseDesktop={() => setNavCollapsed(true)}
                onSelect={(id) => setSelectionId(id)}
              />
            )}

            <div className="pgc-surface flex min-w-0 flex-1 flex-col overflow-hidden">
              {arena && (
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

              {historical && <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-[11px] text-ink2">
                <span>{arena?.basis === "archived" ? "当日收盘留档" : "按内置规则重算 · 缺少当时留档"} · 只使用截至当日的行情</span>
                <Link className="text-optic" href={withFilters("/theme", {day, sector:drillSector?.code, level:drillSector?.level})}>当日板块</Link>
              </div>}
              {!historical && arena && (
                <StrategyBriefBar
                  arena={arena}
                  selectionId={selectionId}
                  activeSummary={activeStrategySummary}
                  ranking={ranking.control}
                  selectedCount={visibleSelections.length}
                  onStudy={()=>study({symbols:visibleSelections,focus:visibleSelections[0],source:"策略选股 · "+arena.trade_date,
                    period:"日线",toDay:arena.live_status?.is_live?undefined:arena.trade_date,
                    question:"逐只比较涨跌、资金和行业强弱，找出与候选逻辑相悖的证据。",
                    excerpt:arena.selected_strategy.tagline,intent:"deep"})}
                  analyzing={analyzing}
                  navCollapsed={navCollapsed}
                  onExpandNav={() => setNavCollapsed(false)}
                  onOpenMobileNav={() => setMobileNavOpen(true)}
                  onOpenPlaybook={() => setPlaybookOpen(true)}
                  onGoEvolution={() => handleModeChange("evolution")}
                  onBatchAdd={() => void handleAddToBattlePlan(visibleSelections)}
                />
              )}

              {!historical && arena && (selectionId === "first_board" || arena.live_status?.is_live) && (
                <div className="shrink-0 px-3 py-1.5">
                  <FirstBoardLiveStrip
                    strategyId={selectionId}
                    tradeDate={arena.trade_date}
                    liveStatus={arena.live_status}
                    brokenAlerts={arena.broken_alerts}
                    onSelectStock={(sym) => selectStock(sym, true, arenaQueue)}
                  />
                </div>
              )}

              {drillSector && (
                <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-optic/35 bg-optic/10 px-3.5 py-1.5 text-[11px]">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded bg-optic px-1.5 py-0.5 text-[10px] font-bold text-slate-950">
                      限定板块
                    </span>
                    <span className="font-bold text-ink1">
                      {arena?.sector_scope?.sector_name || drillSector.name || drillSector.code}
                    </span>
                    {arena?.sector_scope && (
                      <span className="font-mono-num text-[10.5px] text-ink2">
                        策略命中 <b className="text-up">{arena.sector_scope.strategy_matched_count}</b> 只 · 已返回成分{" "}
                        <b className="text-ink1">{arena.sector_scope.total_returned}</b> / {arena.sector_scope.member_count} 只
                      </span>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={handleClearDrillSector}
                    className="inline-flex items-center gap-1 rounded border border-optic/40 bg-panel px-2 py-0.5 text-[10.5px] font-medium text-optic hover:bg-optic hover:text-slate-950"
                  >
                    清除板块限定
                    <X className="h-3 w-3" />
                  </button>
                </div>
              )}

              {arenaError && arena && (
                <span role="status" className="px-3 py-1 text-xs text-gold">更新失败，暂时保留上次结果。可点击刷新重试。</span>
              )}
              <div ref={resultsRef} className="min-h-0 flex-1 space-y-3 overflow-y-auto px-3 pb-3 pt-1">
                {arenaError && !arena ? (
                  <div className="mx-auto max-w-md rounded-xl border border-statusDanger/35 bg-statusDanger/10 p-5 text-center text-xs text-statusDanger">
                    <div className="font-semibold">{arenaError}</div>
                    {!day && origin && <button type="button" className="desk-button text-optic" onClick={() => changeDate(origin)}>
                      回看 {origin}
                    </button>}
                    <button
                      type="button"
                      onClick={() => fetchArena({ refresh: true })}
                      className="mt-3 rounded-lg border border-statusDanger/50 px-3 py-1 font-semibold hover:bg-statusDanger hover:text-white"
                    >
                      重新加载
                    </button>
                  </div>
                ) : loading && !arena ? (
                  <div className="space-y-3">
                    <ChartSkeleton
                      heightClass="h-[260px]"
                      label="正在读取当日候选与已有验真记录…"
                    />
                    <TableRowsSkeleton rows={6} cols={5} />
                  </div>
                ) : arena && !items.length ? (
                  <NoQualifiedCandidates
                    arena={arena}
                    onScene={setSelectionId}
                    selection={candidates}
                    scope={scope}
                    onReset={() => { changeScope("all"); setDisplayMode("table"); }}
                  />
                ) : (
                  <>
                    {!listFirst && chart}
                    {arena && (historical || displayMode === "split" || displayMode === "table") && (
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
                        onSelectStock={historical ? symbol => router.push(replayStock(symbol,day)) : selectStock}
                        onOpenContextMenu={openStockContextMenu}
                        onOpenDualCompare={openDualCompare}
                        onOpenDrill={(symbol) => openDrillModal({ symbol, mode: "target" })}
                        onAddBattlePlan={(syms) => void handleAddToBattlePlan(syms)}
                      />
                      {narrow && paging}
                      </div>
                    )}
                    {listFirst && chart}
                  </>
                )}
              </div>
            </div>
          </div>
        )}
      </section>

      {!historical && !poolCollapsed && (
        <ResearchPoolSidebar
          researchPool={researchPool}
          positionCapPct={arena?.stage_verified===false ? null:arena?.emotion.position_cap_pct ?? null}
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
          open={playbookOpen}
          arena={arena}
          activeSummary={activeStrategySummary}
          onClose={() => setPlaybookOpen(false)}
          onGoEvolution={() => handleModeChange("evolution")}
        />
      )}
    </div>
  );
}

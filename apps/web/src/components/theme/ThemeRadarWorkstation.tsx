"use client";
import { EmptyState } from "@/components/shared/EmptyState";
import { useSheetField } from "@/hooks/useSheetField";
import { useScrollPlace } from "@/hooks/useScrollPlace";
import { useCallback, useEffect, useMemo } from "react";
import { useThemeSearch } from "./useThemeSearch";
import { themeBoardQuery } from "@/lib/workspaceQueries";
import { FetchingBar } from "@/components/shared/FetchingBar";
import { keepPreviousData, useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { ChevronDown, ChevronUp, Grid2X2, List, RefreshCw } from "lucide-react";
import { useSectorActions } from "./useSectorActions";
import { SubthemeCrossMarketView, SubthemeToggle } from "./SubthemeCrossMarketView";
import { EmotionMinuteCard } from "./EmotionMinuteCard";
import { ThemeHotLiveStrip } from "./ThemeHotLiveStrip";
import { ThemeMainlineBar } from "./ThemeMainlineBar";
import { sectorResonanceApi, type SectorTrack, type SectorResonanceSortKey } from "@/lib/sectorResonanceApi";
import { useTerminalStore, type QuickViewQueueContext } from "@/stores/useTerminalStore";
import { ThemeConstituentsPanel } from "./ThemeConstituentsPanel";
import { ThemeMainlineCompareChart } from "./ThemeMainlineCompareChart";
import { ThemeSectorSidebar, type ThemeDimKey } from "./ThemeSectorSidebar";
import { ThemeTrendCapitalCharts } from "./ThemeTrendCapitalCharts";
import type { ThemeHorizonKey } from "./HorizonTabs";
import { SectorMap } from "./SectorMap";
import { StyleDrawer } from "./StyleDrawer";
import { SectorDossier } from "./SectorDossier";
import { ThemeCapital, ThemeEvidence, ThemeHeading } from "./ThemeEvidence";
import { dayIsValid, exactDay, readTheme, sectorTarget, setFilters, withFilters } from "./discoveryRoute";
import { DiscoveryDay, InvalidDay } from "./DiscoveryDay";
import { missingSectorMessage, nextOffset } from "./themeDiscovery";

export function ThemeRadarWorkstation({ embedded = false }: { embedded?: boolean } = {}) {
  const params = useSearchParams();
  const config = readTheme(params);
  const targetThemeQuery = useTerminalStore((s) => s.targetThemeQuery);
  const consumeTargetThemeQuery = useTerminalStore((s) => s.consumeTargetThemeQuery);
  useEffect(() => {
    if (!targetThemeQuery) return;
    setFilters({ level: "CONCEPT", track: null, pick: null, q: targetThemeQuery, sector: null, subtheme: null, panel: "detail", day: null });
    consumeTargetThemeQuery();
  }, [targetThemeQuery, consumeTargetThemeQuery]);
  const searchRouteKey = [params.get("panel"), params.get("pick"), params.get("sector"), params.get("name"), params.get("tab"), params.get("subtheme"), params.get("day"), params.get("level"), config.keyword].join("|");
  if (config.day && !dayIsValid(config.day)) return <InvalidDay reset={() => setFilters({ day: null })} />;
  if (config.showSubtheme) return <SubthemeCrossMarketView {...config} embedded={embedded} />;
  return <ThemeRadar config={config} embedded={embedded} searchRouteKey={searchRouteKey} />;
}

function ThemeRadar({ config, embedded, searchRouteKey }: { config: ReturnType<typeof readTheme>; embedded: boolean; searchRouteKey: string }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const selectStock = useTerminalStore((s) => s.selectStock);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const { dimension, track, sortBy, keyword, selectedCode, horizon, showMap, mobileDetail, day } = config;
  const { searchQ, onChangeSearchQ, onSelectHotTheme, resetSearch, cancelPendingSearch } = useThemeSearch(keyword, searchRouteKey);
  const [expandedDetail, setExpandedDetail] = useSheetField("expanded-sector", false);
  const setTrack = (track: SectorTrack) => setFilters({ track, pick: null, sector: null, name: null });
  const setSortBy = (sort: SectorResonanceSortKey) => setFilters({ sort });
  const setHorizon = (horizon: ThemeHorizonKey) => setFilters({ horizon });

  const [showCompare, setShowCompare] = useSheetField("compare-sectors", false);
  const intraday = horizon === "intraday";
  const { element: detailRef } = useScrollPlace<HTMLElement>(
    showMap ? "" : ["sector-detail", dimension, selectedCode, horizon, day].join("/")
  );
  const openSector = (code: string) => {
    cancelPendingSearch();
    setFilters({ level: effectiveLevel, pick: code, sector: null, name: null, panel: "detail" });
    if (window.matchMedia("(max-width: 1023px)").matches) setShowCompare(false);
    detailRef.current?.scrollTo({ top: 0 });
  };

  const boardQuery = useInfiniteQuery({
    ...themeBoardQuery(config),
    placeholderData: keepPreviousData,
  });
  const board = boardQuery.data?.pages[0];
  const ranked = useMemo(() => {
    const rows = boardQuery.data?.pages.flatMap((page) => page.sectors) ?? [];
    if (boardQuery.isPlaceholderData || track === "all" || board?.discovery_counts) return rows;
    return rows.filter((s) => s.discovery_tracks?.includes(track));
  }, [boardQuery.data, boardQuery.isPlaceholderData, board?.discovery_counts, track]);
  const effectiveLevel: ThemeDimKey = board?.level ?? dimension;
  const scope = board?.trade_date;
  const setSelectedCode = (pick: string) => setFilters({ level: effectiveLevel, pick, sector: null, name: null });
  const exactLevel = boardQuery.isPlaceholderData || effectiveLevel === dimension;
  const fromBoard = exactLevel ? sectorTarget(ranked, selectedCode, !boardQuery.hasNextPage) : undefined;
  const needsTarget = Boolean(!boardQuery.isPlaceholderData && exactLevel && selectedCode && scope && !fromBoard && boardQuery.hasNextPage && !keyword);
  const target = useQuery({
    queryKey: ["theme", "target", effectiveLevel, scope, selectedCode, track],
    queryFn: () =>
      sectorResonanceApi
        .getBoard({
          level: effectiveLevel,
          q: selectedCode,
          trade_date: scope,
          track,
          limit: 120,
        })
        .then((data) => exactDay(data, scope)),
    enabled: needsTarget,
    staleTime: 60000,
    retry: false,
  });
  const outside =
    needsTarget && target.data?.level === effectiveLevel
      ? sectorTarget(target.data.sectors, selectedCode, !target.data.has_more)
      : undefined;
  const sectors = useMemo(() => (outside ? [outside, ...ranked] : ranked), [outside, ranked]);
  const selectedSector = selectedCode
    ? (fromBoard ?? outside)
    : (sectors.find((s) => s.sector_name === keyword) ??
      (showMap ? sectors.reduce((a, b) => (a.amount_yi > b.amount_yi ? a : b), sectors[0]) : sectors[0]));
  const selected = selectedSector?.sector_code ?? "";
  const boardLoading = !board && (boardQuery.isPending || keyword !== searchQ.trim()) || (needsTarget && target.isPending);
  const targetMissing = !boardLoading && !boardQuery.isError && !!selectedCode && !selected;
  const category = effectiveLevel === "CONCEPT" ? "实战题材" : effectiveLevel === "INDUSTRY" ? "标准行业" : "产业大类";
  const missing = missingSectorMessage(board?.coverage, targetMissing, target.isError);

  const jumpToSector = (code: string) => {
    cancelPendingSearch();
    if (!sectors.some((row) => row.sector_code === code)) {
      setFilters({ track: null, q: null });
    }
    openSector(code);
  };

  useEffect(() => {
    if (!selected && !boardLoading && !boardQuery.isPlaceholderData) {
      setExpandedDetail(false);
      if (mobileDetail) setFilters({ panel: "list" });
    }
  }, [selected, boardLoading, mobileDetail, setExpandedDetail, boardQuery.isPlaceholderData]);

  const days = intraday ? 5 : Number(horizon);
  const trend = useQuery({
    placeholderData: selected && scope ? keepPreviousData : undefined,
    queryKey: ["theme", "history", selected, effectiveLevel, scope, horizon],
    queryFn: () =>
      sectorResonanceApi
        .getHistory(selected, { level: effectiveLevel, days, intraday, trade_date: scope })
        .then((data) => exactDay(data, scope)),
    enabled: Boolean(selected && scope),
    staleTime: 60000,
  });
  const stocks = useInfiniteQuery({
    placeholderData: selected && scope ? keepPreviousData : undefined,
    queryKey: ["theme", "member-pages", selected, effectiveLevel, scope],
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      sectorResonanceApi
        .getMembers(selected, {
          level: effectiveLevel,
          limit: 100,
          offset: pageParam,
          trade_date: scope,
        })
        .then((data) => exactDay(data, scope)),
    getNextPageParam: (page) => nextOffset(page, page.items.length),
    enabled: Boolean(selected && scope),
    staleTime: 60000,
    retry: false,
  });
  const stockRows = useMemo(() => {
    const rows = stocks.data?.pages.flatMap((page) => page.items) ?? [];
    return Array.from(new Map(rows.map((row) => [row.symbol, row])).values());
  }, [stocks.data]);
  const comparison = useQuery({
    placeholderData: scope ? keepPreviousData : undefined,
    queryKey: ["theme", "compare", effectiveLevel, horizon, scope, selected],
    queryFn: () =>
      sectorResonanceApi
        .getMainlinesCompare({
          level: effectiveLevel,
          days,
          intraday,
          top_n: 6,
          trade_date: scope,
          selected,
        })
        .then((data) => exactDay(data, scope)),
    enabled: showCompare && Boolean(scope),
    staleTime: 60_000,
  });
  const changing = boardQuery.isPlaceholderData;
  const changingDetail = changing || trend.isPlaceholderData || stocks.isPlaceholderData;
  const updating = boardQuery.isFetching || target.isFetching || trend.isFetching || stocks.isFetching ||
    (showCompare && comparison.isFetching);
  const refresh = () => {
    void boardQuery.refetch();
    if (needsTarget) void target.refetch();
    if (selected && scope) {
      void trend.refetch();
      void stocks.refetch();
    }
    if (showCompare && scope) void comparison.refetch();
    void queryClient.invalidateQueries({ queryKey: ["market", "themes-hot-live"] });
    void queryClient.invalidateQueries({ queryKey: ["market", "emotion-minute"] });
  };

  const { handleAddWatchlist, handleAddBattlePlan } = useSectorActions();
  const handleQuickViewStock = useCallback(
    (symbol: string, queue: QuickViewQueueContext) =>
      selectStock(symbol, true, day ? { ...queue, day } : queue),
    [selectStock, day]
  );

  const openStock = (symbol: string) =>
    selectStock(symbol, true, day ? { day, title: selectedSector?.sector_name ?? "市场全景", items: [] } : undefined);
  const firstPage = stocks.data?.pages[0];
  const mapOpen = showMap && !!selectedSector;
  const inspect = () => {
    cancelPendingSearch();
    setFilters({ level: effectiveLevel, panel: "detail", pick: selected });
  };

  return (
    <div
      data-preview-day={day || undefined}
      className={
        embedded
          ? "relative flex h-full min-h-0 flex-col overflow-hidden bg-app"
          : "relative flex h-[calc(100dvh-100px)] min-h-0 flex-col overflow-hidden bg-app md:h-[calc(100dvh-44px)] lg:h-full lg:min-h-0"
      }
    >
      <FetchingBar active={updating} />
      <div className="pgc-market-nav flex h-9 min-w-0 shrink-0 items-center gap-1 border-b border-hairline bg-panel px-2.5">
        <div className="flex min-w-0 items-center gap-0.5 overflow-x-auto text-xs text-ink2 [scrollbar-width:none] sm:gap-1">
          <button
            type="button"
            className="desk-button"
            aria-label={mapOpen ? "板块榜单" : "热力图"}
            disabled={changing || !selectedSector}
            onClick={() => {
              cancelPendingSearch();
              setFilters({ level: effectiveLevel, panel: mapOpen ? "list" : "map", pick: selected });
              setShowCompare(false);
            }}
          >
            <span className="max-[399px]:hidden">{mapOpen ? "板块榜单" : "热力图"}</span>
            {mapOpen ? <List size={16} className="min-[400px]:hidden" /> : <Grid2X2 size={16} className="min-[400px]:hidden" />}
          </button>
          {!embedded && (
            <SubthemeToggle active={false} onChange={() => {
              cancelPendingSearch();
              setShowCompare(false);
              setFilters({ panel: "subtheme", subtheme: null, sector: null });
            }} />
          )}
          <DiscoveryDay day={day} asOf={scope} change={(day) => { cancelPendingSearch(); setFilters({ day }); }} />
          <div className="contents" inert={changing}>
            <StyleDrawer day={scope} />
            <SectorDossier key={selected + scope} row={selectedSector} />
          </div>
          {day && selectedSector && (
            <span className="font-mono-num hidden shrink-0 text-[11px] text-ink2 xl:inline">
              {selectedSector?.archived
                ? "收盘归档"
                : selectedSector?.member_date
                  ? "成分截至 " + selectedSector.member_date
                  : "按当时名录复算"}
            </span>
          )}
          <button
            type="button"
            onClick={() => {
              cancelPendingSearch();
              setFilters({ panel: "list" });
              setShowCompare((v) => !v);
            }}
            aria-expanded={showCompare}
            aria-label="多主线轮动对比"
            disabled={!scope}
            className="inline-flex h-8 shrink-0 items-center gap-1 whitespace-nowrap rounded-subtle border border-hairline bg-rail px-1.5 text-xs hover:text-optic aria-expanded:bg-optic/10 aria-expanded:text-optic disabled:opacity-50"
          >
            <span className="hidden sm:inline">多主线轮动对比</span>
            <span className="sm:hidden">对比</span>
            <span className="max-[399px]:hidden">{showCompare ? <ChevronUp size={14} /> : <ChevronDown size={14} />}</span>
          </button>
          <button
            type="button"
            onClick={refresh}
            disabled={boardQuery.isFetching}
            aria-label="刷新题材数据"
            title="刷新题材数据"
            className="grid h-8 w-8 shrink-0 place-items-center rounded-subtle hover:bg-subtle hover:text-optic"
          >
            <RefreshCw size={14} className={boardQuery.isFetching ? "animate-spin text-optic" : ""} />
          </button>
        </div>
      </div>
      <div className="contents" inert={changing}>
        {!mapOpen && (scope || mobileDetail) && (
          <ThemeMainlineBar
            scope={scope}
            mobileDetail={mobileDetail}
            missing={targetMissing ? missing : undefined}
            selected={selected}
            sectors={board?.focus_top5 ?? []}
            onBack={() => {
              cancelPendingSearch();
              setFilters({ panel: "list" });
              setShowCompare(false);
            }}
            onReset={resetSearch}
            onSelect={jumpToSector}
          />
        )}
        {!mapOpen && (
          <>
            <ThemeHotLiveStrip day={day} onSelectTheme={onSelectHotTheme} onOpenStock={openStock} />
            <EmotionMinuteCard tradeDate={day || undefined} />
          </>
        )}
        {showCompare && (
          <div inert={comparison.isPlaceholderData} className="mt-1 max-h-[62%] min-w-0 shrink-0 overflow-y-auto rounded-card border border-hairline bg-panel sm:max-h-[53%]">
            <ThemeMainlineCompareChart
              data={comparison.data ?? null}
              loading={comparison.isFetching}
              horizon={horizon}
              stamp={config.stamp}
              selectedCode={selected}
              onChangeHorizon={setHorizon}
              onSelectSector={jumpToSector}
              onOpenDay={(day, code, at) => {
                cancelPendingSearch();
                setShowCompare(false);
                setFilters({ day, at, sector: code, pick: code, level: effectiveLevel, q: null, track: null, panel: "detail" });
              }}
            />
            {comparison.isError && (
              <button type="button" className="p-2 text-xs text-optic" onClick={() => void comparison.refetch()}>
                重试轮动对比
              </button>
            )}
          </div>
        )}
      </div>
      {mapOpen ? (
        <div className="contents" inert={changingDetail}>
          <SectorMap
            historical={!!day}
            rows={sectors}
            selected={selectedSector}
            stocks={stockRows}
            history={trend.data}
            loading={stocks.isPending}
            failed={stocks.isError}
            openStock={openStock}
            onSelect={setSelectedCode}
            inspect={inspect}
          />
        </div>
      ) : (
        <div className="pgc-section-row flex min-h-0 flex-1 flex-col lg:flex-row lg:overflow-hidden">
          <div
            className={`${mobileDetail ? "hidden" : "block"} ${expandedDetail ? "lg:hidden" : "lg:block"} pgc-sector-list h-full min-h-0 shrink-0 lg:w-[320px] xl:w-[338px]`}
          >
            <ThemeSectorSidebar
              dimension={dimension}
              sortBy={sortBy}
              searchQ={searchQ}
              sectors={sectors}
              selectedCode={selected}
              loading={boardLoading}
              track={track}
              counts={board?.discovery_counts}
              fallback={Boolean(!changing && board && effectiveLevel !== dimension && !missing)}
              missing={missing}
              onChangeDimension={(next) => {
                resetSearch();
                setFilters({ level: next, track: null });
              }}
              onTrack={setTrack}
              onChangeSortBy={setSortBy}
              onChangeSearchQ={onChangeSearchQ}
              onSelectSector={(code) => { if (!changing) openSector(code); }}
              error={boardQuery.isError}
              onRetry={refresh}
              hasMore={!changing && boardQuery.hasNextPage}
              fetchingMore={boardQuery.isFetchingNextPage}
              onMore={() => void boardQuery.fetchNextPage()}
            />
          </div>
          <section
            inert={changingDetail && !!selectedSector}
            ref={detailRef}
            aria-label="板块详情"
            className={`pgc-theme-scroll ${mobileDetail ? "block" : "hidden"} min-w-0 flex-1 overflow-y-auto lg:block`}
          >
            {selectedSector ? (
              <>
                <ThemeHeading row={selectedSector} />
                {(stocks.isError || trend.isError || boardQuery.isRefetchError) && (
                  <div role="status" className="flex items-center justify-between gap-2 bg-gold/10 px-4 py-2 text-xs text-gold">
                    部分板块数据暂时无法读取
                    <button type="button" onClick={refresh} className="rounded-subtle bg-gold/15 px-3 py-1.5">
                      重新载入
                    </button>
                  </div>
                )}
                <div
                  className={`pgc-theme-detail grid ${expandedDetail ? "" : "xl:grid-cols-[minmax(0,1fr)_266px] 2xl:grid-cols-[minmax(0,1fr)_286px]"}`}
                >
                  <div className="min-w-0 space-y-1 bg-panel">
                    <div className="px-3 pt-3">
                      <ThemeTrendCapitalCharts
                        history={trend.data ?? null}
                        loading={trend.isPending}
                        horizon={horizon}
                        stamp={config.stamp}
                        expanded={expandedDetail}
                        onChangeHorizon={setHorizon}
                        onToggleExpand={() => setExpandedDetail((v) => !v)}
                      />
                    </div>
                    <ThemeCapital row={selectedSector} history={trend.data} openStock={openStock} />
                  </div>
                  {!expandedDetail && (
                    <ThemeEvidence row={selectedSector} openStock={openStock} members={firstPage} loading={stocks.isPending} />
                  )}
                </div>
                <ThemeConstituentsPanel
                  key={selected + scope}
                  tradeDate={scope!}
                  historical={!!day}
                  sectorCode={selected}
                  sectorName={selectedSector.sector_name}
                  level={effectiveLevel}
                  items={stockRows}
                  loading={stocks.isPending}
                  eligible={firstPage?.eligible_count}
                  total={firstPage?.member_count}
                  hasMore={stocks.hasNextPage}
                  fetchingMore={stocks.isFetchingNextPage}
                  onMore={() => void stocks.fetchNextPage()}
                  onQuickViewStock={handleQuickViewStock}
                  onAddWatchlist={handleAddWatchlist}
                  onAddBattlePlan={handleAddBattlePlan}
                  onOpenInScreener={() =>
                    router.push(
                      withFilters("/screener", {
                        sector: selected,
                        level: effectiveLevel,
                        name: selectedSector.sector_name,
                        day,
                        observed: day ? null : scope,
                      })
                    )
                  }
                  onContextMenu={openStockContextMenu}
                />
              </>
            ) : (
              <div role="status" className="flex h-full flex-col items-center justify-center gap-3 text-center text-xs text-ink2">
                {boardLoading ? (
                  "正在加载板块走势和资金流向…"
                ) : boardQuery.isError ? (
                  <button type="button" onClick={refresh} className="rounded-subtle bg-optic/10 px-3 py-2 text-optic">
                    {day ? "重新载入当日快照" : "重新载入题材行情"}
                  </button>
                ) : (
                  <>
                    <EmptyState title={missing || (day ? "当日暂无匹配的板块快照" : `暂无${category}详情`)} />
                    {day && missing && (
                      <button type="button" className="desk-button text-optic" onClick={() => setFilters({ day: null })}>
                        返回最近交易日
                      </button>
                    )}
                    {(track !== "all" || searchQ || targetMissing) && (
                      <button
                        type="button"
                        className="rounded-subtle bg-optic/10 px-3 py-2 text-optic"
                        onClick={() => {
                          resetSearch();
                          setTrack("all");
                        }}
                      >
                        清除筛选
                      </button>
                    )}
                  </>
                )}
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}

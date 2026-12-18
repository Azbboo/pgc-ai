"use client";

import { useAuctionMatrix } from "./useAuctionMatrix";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { replayStock, setFilters, withFilters } from "@/components/theme/discoveryRoute";
import { cnSession } from "@/lib/domesticSession";
import { AuctionExpectations } from "./AuctionExpectations";
import { shanghaiDay } from "./auctionPlan";
import { useSmallWorkspace } from "@/hooks/useNarrowScreen";
import { AuctionScenarioDialog } from "@/components/deduction/AuctionJudgePanel";
import { useAuctionPlan } from "./useAuctionPlan";
import { fmtPct } from "@/lib/formatters";
import { Play, RefreshCw, Sunrise } from "lucide-react";
import { TableRowsSkeleton } from "@/components/shared/SkeletonLoader";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { FetchingBar } from "@/components/shared/FetchingBar";
import type { AuctionStrategyFilter } from "@/types/callAuction";
import { auctionFilters } from "@/lib/screenerQueries";
import { AuctionCandidateCards } from "./AuctionCandidateCards";
import { AuctionAiBadge } from "./AuctionAiBadge";
import { AuctionDatePicker } from "./AuctionDatePicker";
import { AuctionSectorBoard } from "./AuctionSectorBoard";
import { AuctionSectorDiagnosisBar } from "./AuctionSectorDiagnosisBar";
import { AuctionWindVaneStrip } from "./AuctionWindVaneStrip";

interface CallAuctionWorkspaceProps {
  poolToggle?: React.ReactNode;
  selectedDate: string;
  setSelectedDate: (next: string) => void;
  onSelectStock: (symbol: string) => void;
  onAddToPool: (symbol: string, stratLabel: string) => void;
}

export function CallAuctionWorkspace({ poolToggle, onSelectStock, selectedDate, setSelectedDate, onAddToPool }: CallAuctionWorkspaceProps) {
  const small = useSmallWorkspace();
  const hidePersonal = useTerminalStore((s) => s.privacyMode || s.hideResearch || s.hideSymbols);
  const authUser = useAuthStore((s) => s.authUser);

  const router = useRouter();
  const params = useSearchParams();
  const { strategyFilter, selectedSector } = auctionFilters(params);
  const setSelectedSector = (auctionSector: string | null) => setFilters({ auctionSector, mode: "auction" });
  const setStrategyFilter = (auctionScene: AuctionStrategyFilter) => setFilters({ auctionScene, mode: "auction" });
  const {
    availableDates,
    latestDate,
    matrix,
    allMarketCount,
    changing,
    fetching,
    outcomes,
    sectorHistory,
    sectorHistoryLoading,
    stale,
    loading,
    runningManual,
    fetchMatrix,
    handleManualRun,
  } = useAuctionMatrix(selectedDate, selectedSector, strategyFilter);
  const tradeDate = matrix?.trade_date || selectedDate || (!loading ? shanghaiDay() : "");
  const isReplay = Boolean(selectedDate || matrix?.is_historical_replay || (tradeDate && tradeDate !== shanghaiDay()));
  const comparison = useAuctionPlan(tradeDate, isReplay);
  const accountDay = tradeDate + ":" + (hidePersonal ? "private" : (authUser?.user_id ?? "guest"));
  const inspect = (symbol: string) => (isReplay && tradeDate ? router.push(replayStock(symbol, tradeDate)) : onSelectStock(symbol));
  const activeSectorObj = selectedSector
    ? ((matrix?.sector_board ?? []).find((s) => s.theme_code === selectedSector || s.theme_name === selectedSector) ?? null)
    : null;
  const activeSectorName = selectedSector ? activeSectorObj?.theme_name || sectorHistory?.theme_name || selectedSector : null;

  const hasStats = Boolean(matrix && !isReplay && outcomes && outcomes.total > 0);
  const noSnapshot =
    !loading &&
    (!matrix ||
      (!matrix.sector_board.length &&
        !matrix.candidates.length &&
        !matrix.locked_limit_bellwethers.length &&
        !matrix.nuclear_warnings.length &&
        !matrix.overheat_warnings.length &&
        !selectedSector &&
        !availableDates.some((d) => d.trade_date === matrix.trade_date && d.stock_count > 0)));
  const mostRecent = availableDates.find((d) => d.stock_count > 0 && d.trade_date !== matrix?.trade_date);

  const board = (
    <AuctionSectorBoard
      sectors={matrix?.sector_board ?? []}
      selectedSector={selectedSector}
      allCandidateCount={allMarketCount || (matrix?.strategy_counts?.all ?? 0)}
      onSelectSector={setSelectedSector}
    />
  );
  return (
    <div className="relative flex min-h-0 min-w-0 flex-1 flex-col bg-app lg:overflow-hidden">
      <FetchingBar active={fetching || sectorHistoryLoading} />
      <div className="flex min-h-9 shrink-0 flex-wrap items-center justify-between gap-1.5 border-b border-hairline bg-rail/60 px-2 py-1 lg:px-3">
        <div className="flex flex-wrap items-center gap-2 text-xs max-lg:contents">
          <Sunrise className="hidden h-4 w-4 text-gold lg:block" />

          <AuctionDatePicker
            availableDates={availableDates}
            selectedDate={selectedDate}
            fallbackDate={tradeDate || latestDate}
            onSelectDate={(nextDate) => {
              setSelectedSector(null);
              setSelectedDate(nextDate);
            }}
          />

          <span
            className={`font-mono-num tabular-nums rounded-[5px] px-2 py-0.5 text-[10.5px] max-lg:order-3 font-semibold ${
              isReplay
                ? "border-purpleWarn/45 bg-purpleWarn/15 text-purpleWarn"
                : matrix?.phase === "CANCELABLE_0915_0920"
                  ? "border-down/50 bg-down/15 text-down"
                  : matrix?.phase === "FROZEN_0925"
                    ? "border-up/45 bg-up/15 text-up"
                    : "border-gold/45 bg-gold/15 text-gold"
            }`}
          >
            {matrix?.phase_label || (noSnapshot ? "竞价记录待补充" : "正在读取竞价…")}
          </span>
          <AuctionAiBadge status={matrix?.ai_status} label={matrix?.ai_status_label} />
        </div>

        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          {poolToggle}
          {stale && (
            <span role="status" className="text-gold">
              更新中断，显示上次记录
            </span>
          )}
          {hasStats && outcomes && (
            <div className="hidden items-center gap-4 text-xs text-ink2 xl:flex">
              <span title={[outcomes.first_date, outcomes.last_date].filter(Boolean).join(" 至 ")}>
                近 <span className="font-mono-num tabular-nums">{outcomes.actual_days ?? outcomes.days}</span> 个样本日 <b className="font-mono-num tabular-nums text-ink1">{outcomes.total}</b> 笔
              </span>
              <span title="当日封住涨停，或次日最高涨幅达到 5%，或次日收涨至少 4%。仅统计已取得次日收盘的记录">
                强势占比 <b className="font-mono-num tabular-nums text-gold">{fmtPct(outcomes.big_meat_rate, 1, false)}</b>
              </span>
              <span>
                开盘至收盘 <b className="font-mono-num tabular-nums text-ink1">{fmtPct(outcomes.avg_t0_o2c)}</b>
              </span>
              <span>
                次日收盘 <b className="font-mono-num tabular-nums text-ink1">{fmtPct(outcomes.avg_t1_close)}</b>
              </span>
            </div>
          )}

          <button
            type="button"
            disabled={fetching}
            onClick={() => {
              comparison.refresh();
              void fetchMatrix();
            }}
            className="flex items-center gap-1 rounded-[4px] border border-hairline bg-panel px-2 py-1 text-ink1 hover:border-optic/60"
          >
            <RefreshCw className={`h-3 w-3 ${fetching ? "animate-spin" : ""}`} />
            刷新
          </button>

          {tradeDate && !changing && (
            <AuctionScenarioDialog
              key={accountDay}
              day={tradeDate}
              anchors={[...(matrix?.locked_limit_bellwethers ?? []), ...(matrix?.candidates ?? []), ...(comparison.book?.items ?? [])]}
            />
          )}
          {authUser?.role === "admin" &&
            matrix &&
            !isReplay &&
            cnSession(new Date()).minute >= 565 &&
            cnSession(new Date()).state === "trading" && (
              <button
                type="button"
                disabled={runningManual || changing}
                onClick={() => void handleManualRun()}
                className="flex items-center gap-1 rounded-[5px] bg-gold px-2 py-1 font-semibold text-[var(--gold-ink)] hover:brightness-105 disabled:opacity-50"
              >
                <Play className="h-3 w-3" />
                {runningManual ? "重算中..." : "手动定格"}
              </button>
            )}
        </div>
      </div>

      <div className="contents" inert={changing}>
        <AuctionExpectations {...comparison} inspect={inspect} />

        {noSnapshot ? (
          <section
            role="status"
            className="pgc-surface mt-2 flex min-h-48 flex-1 overflow-auto flex-col items-center justify-center gap-4 p-5 text-center"
          >
            <Sunrise size={28} className="text-gold" strokeWidth={1.6} />
            <h2 className="font-semibold">{matrix ? "这一天还没有可核对的竞价记录" : "暂时无法读取该日竞价"}</h2>
            <p className="max-w-sm text-xs leading-6 text-ink2">需要同日撮合价、竞价量和成交额才能核对。你可以先从日线回看板块表现。</p>
            <div className="flex flex-wrap justify-center gap-2">
              {selectedDate && (
                <button className="desk-button" onClick={() => setSelectedDate("")}>
                  回到最新竞价
                </button>
              )}
              {mostRecent && (
                <button className="desk-button" onClick={() => setSelectedDate(mostRecent.trade_date)}>
                  查看 <time className="font-mono-num tabular-nums">{mostRecent.trade_date}</time> 竞价
                </button>
              )}
              <Link className="desk-button bg-subtle" href={withFilters("/theme", { day: tradeDate })}>
                板块热力图
              </Link>
              <Link className="desk-button replay-entry" href={withFilters("/replay", { day: tradeDate })}>
                强弱回放
              </Link>
            </div>
          </section>
        ) : loading && !matrix ? (
          <div className="p-4">
            <TableRowsSkeleton rows={8} cols={6} />
          </div>
        ) : (
          <>
            <AuctionWindVaneStrip
              bellwethers={matrix?.locked_limit_bellwethers ?? []}
              nuclearWarnings={matrix?.nuclear_warnings ?? []}
              overheatWarnings={matrix?.overheat_warnings ?? []}
              onSelectStock={inspect}
            />

            <div className="pgc-section-row pgc-auction flex min-h-0 flex-none flex-col lg:flex-1 lg:flex-row lg:overflow-hidden">
              {small ? (
                <details key={selectedSector || "all"} className="rounded-md border border-hairline bg-panel text-xs">
                  <summary className="cursor-pointer py-2 pl-3 text-ink2">
                    {activeSectorName || "按板块筛选"} · <span className="font-mono-num tabular-nums">{matrix?.sector_board.length || 0}</span> 个方向
                  </summary>
                  {board}
                </details>
              ) : (
                board
              )}

              <section className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-md border border-hairline bg-panel">
                {selectedSector && (
                  <AuctionSectorDiagnosisBar
                    key={selectedSector}
                    sector={activeSectorObj}
                    fallbackName={activeSectorName || selectedSector}
                    sectorHistory={sectorHistory}
                    sectorHistoryLoading={sectorHistoryLoading}
                    onClearSector={() => setSelectedSector(null)}
                  />
                )}
                <AuctionCandidateCards
                  key={accountDay + ":" + matrix?.is_frozen + ":" + matrix?.phase}
                  strategyFilter={strategyFilter}
                  onChangeStrategyFilter={setStrategyFilter}
                  selectedSectorName={activeSectorName}
                  onClearSector={() => setSelectedSector(null)}
                  strategyCounts={matrix?.strategy_counts ?? {}}
                  candidates={matrix?.candidates ?? []}
                  tradeDate={matrix?.trade_date ?? ""}
                  isHistoricalReplay={isReplay}
                  preview={matrix?.phase === "PREVIEW_0920_0925"}
                  plans={comparison.plans}
                  pool={comparison.pool}
                  onSelectStock={inspect}
                  onAddToPool={onAddToPool}
                />
              </section>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

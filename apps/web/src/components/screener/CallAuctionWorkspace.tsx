"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { option, replayStock, setFilters, withFilters } from "@/components/theme/discoveryRoute";
import { cnSession } from "@/lib/domesticSession";
import { AuctionExpectations } from "./AuctionExpectations";
import { useAuctionRefresh } from "./useAuctionRefresh";
import { shanghaiDay } from "./auctionPlan";
import { useSmallWorkspace } from "@/hooks/useNarrowScreen";
import { AuctionScenarioDialog } from "@/components/deduction/AuctionJudgePanel";
import { useAuctionPlan } from "./useAuctionPlan";
import { fmtPct } from "@/lib/formatters";
import { Play, RefreshCw, Sunrise } from "lucide-react";
import { TableRowsSkeleton } from "@/components/shared/SkeletonLoader";
import { callAuctionApi } from "@/lib/callAuctionApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { AuctionDateItem, AuctionMatrixPayload, AuctionOutcomesSummary, AuctionSectorHistoryPayload, AuctionStrategyFilter } from "@/types/callAuction";
import { AuctionCandidateCards } from "./AuctionCandidateCards";
import { AuctionDatePicker } from "./AuctionDatePicker";
import { AuctionSectorBoard } from "./AuctionSectorBoard";
import { AuctionSectorDiagnosisBar } from "./AuctionSectorDiagnosisBar";
import { AuctionWindVaneStrip } from "./AuctionWindVaneStrip";

interface CallAuctionWorkspaceProps {
  selectedDate: string;
  setSelectedDate: (next: string) => void;
  onSelectStock: (symbol: string) => void;
  onAddToPool: (symbol: string, stratLabel: string) => void;
}

export function CallAuctionWorkspace({
  onSelectStock, selectedDate, setSelectedDate,
  onAddToPool,
}: CallAuctionWorkspaceProps) {
  const small=useSmallWorkspace();
  const hidePersonal=useTerminalStore(s=>s.privacyMode||s.hideResearch||s.hideSymbols);
  const authUser = useAuthStore((s) => s.authUser);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const router = useRouter();
  const params = useSearchParams();
  const strategyFilter = option<AuctionStrategyFilter>(params.get("auctionScene"), [
    "r08_weak_to_strong", "r03_leader_relay", "r09_anti_nuke", "auction_hunter",
  ], "all");
  const selectedSector = params.get("auctionSector")?.slice(0,80) || null;
  const setSelectedSector = (auctionSector:string | null) => setFilters({auctionSector,mode:"auction"});
  const setStrategyFilter = (auctionScene:AuctionStrategyFilter) => setFilters({auctionScene,mode:"auction"});
  const [availableDates, setAvailableDates] = useState<AuctionDateItem[]>([]);
  const [latestDate, setLatestDate] = useState<string>("");

  const [matrix, setMatrix] = useState<AuctionMatrixPayload | null>(null);
  const [allMarketCount, setAllMarketCount] = useState<number>(0);
  const [outcomes, setOutcomes] = useState<AuctionOutcomesSummary | null>(null);
  const [sectorHistory, setSectorHistory] = useState<AuctionSectorHistoryPayload | null>(null);
  const [sectorHistoryLoading, setSectorHistoryLoading] = useState(false);
  const [stale,setStale] = useState(false);
  const [loading, setLoading] = useState(true);
  const requests = useRef({ sequence: 0 });
  const [runningManual, setRunningManual] = useState(false);

  useEffect(() => {
    let active = true;
    callAuctionApi
      .getAuctionDates(60)
      .then((res) => {
        if (!active) return;
        setAvailableDates(res.dates ?? []);
        setLatestDate(res.latest_date || "");
      })
      .catch(() => {});
    return () => { active=false; };
  }, [matrix?.trade_date, matrix?.is_frozen]);

  const fetchMatrix = useCallback(
    async (strat: AuctionStrategyFilter, td: string, sec: string | null, silent = false) => {
      const id = ++requests.current.sequence;
      if (!silent) setLoading(true);
      try {
        const [mtx, out] = await Promise.all([
          callAuctionApi.getAuctionMatrix({ trade_date: td || undefined, strategy: strat, sector: sec, include_preview: !td }),
          silent || td ? null : callAuctionApi.getAuctionOutcomes(30).catch(() => null),
        ]);
        if (requests.current.sequence !== id) return;
        if (td && mtx.trade_date !== td) { setMatrix(null); return; }
        setStale(false);
        setMatrix(mtx);
        if (!sec) {
          setAllMarketCount(mtx.strategy_counts?.all ?? mtx.candidates.length);
        }
        if (!silent) setOutcomes(out);
      } catch {
        if (silent && requests.current.sequence === id) setStale(true);
        if (!silent && requests.current.sequence === id) {
          setMatrix(null);
          pushToast({ title: "竞价行情暂时无法更新", tone: "danger" });
        }
      } finally {
        if (requests.current.sequence === id) setLoading(false);
      }
    },
    [pushToast],
  );

  useEffect(() => {
    const batch = requests.current;
    setStale(false);
    setMatrix(null);
    setOutcomes(null);
    void fetchMatrix(strategyFilter, selectedDate, selectedSector);
    return () => { batch.sequence++; };
  }, [strategyFilter, selectedDate, selectedSector, fetchMatrix]);

  useAuctionRefresh(selectedDate,matrix?.trade_date,stale,loading,strategyFilter,selectedSector,fetchMatrix);

  useEffect(() => {
    if (!selectedSector) {
      setSectorHistory(null);
      return;
    }
    let alive = true;
    setSectorHistory(null);
    setSectorHistoryLoading(true);
    callAuctionApi
      .getSectorAuctionHistory(selectedSector, {
        trade_date: selectedDate || matrix?.trade_date || undefined,
        days: 10,
      })
      .then((res) => {
        if (alive) setSectorHistory(res);
      })
      .catch(() => {
        if (alive) setSectorHistory(null);
      })
      .finally(() => {
        if (alive) setSectorHistoryLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [selectedSector, selectedDate, matrix?.trade_date]);

  const handleManualRun = async () => {
    const id = requests.current.sequence;
    setRunningManual(true);
    try {
      const res = await callAuctionApi.triggerManualAuctionRun({
        trade_date: selectedDate || undefined,
        is_frozen: true,
        run_dual_ai: true,
      });
      if (requests.current.sequence === id) await fetchMatrix(strategyFilter, selectedDate, selectedSector);
      const msg = typeof res?.message === "string" && res.message ? res.message : "已提交竞价核对";
      pushToast({ title: msg, tone: res?.ok ? "success" : "danger" });
    } catch {
      pushToast({ title: "竞价重算失败", description:"请核对交易日和竞价资料", tone: "danger" });
    } finally {
      setRunningManual(false);
    }
  };

  const tradeDate = selectedDate || matrix?.trade_date || (!loading ? shanghaiDay() : "");
  const isReplay = Boolean(selectedDate || matrix?.is_historical_replay || (tradeDate && tradeDate !== shanghaiDay()));
  const comparison = useAuctionPlan(tradeDate, isReplay);
  const accountDay=tradeDate+":"+(hidePersonal?"private":authUser?.user_id??"guest");
  const inspect = (symbol:string) => isReplay && tradeDate
    ? router.push(replayStock(symbol,tradeDate)) : onSelectStock(symbol);
  const activeSectorObj = selectedSector
    ? (matrix?.sector_board ?? []).find(
        (s) => s.theme_code === selectedSector || s.theme_name === selectedSector,
      ) ?? null
    : null;
  const activeSectorName = selectedSector
    ? activeSectorObj?.theme_name || sectorHistory?.theme_name || selectedSector
    : null;

  const hasStats = Boolean(matrix && !isReplay && outcomes && outcomes.total > 0);
  const noSnapshot = !loading && (!matrix || (
    !matrix.sector_board.length && !matrix.candidates.length && !matrix.locked_limit_bellwethers.length &&
    !matrix.nuclear_warnings.length && !matrix.overheat_warnings.length && !selectedSector &&
    !availableDates.some(d => d.trade_date === matrix.trade_date && d.stock_count > 0)
  ));
  const mostRecent = availableDates.find(d => d.stock_count > 0 && d.trade_date !== matrix?.trade_date);

  const board=(<AuctionSectorBoard
              sectors={matrix?.sector_board ?? []}
              selectedSector={selectedSector}
              allCandidateCount={allMarketCount || (matrix?.strategy_counts?.all ?? 0)}
              onSelectSector={setSelectedSector}
            />);
  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col bg-app lg:overflow-hidden">
      <div className="mt-2 flex shrink-0 flex-wrap items-center justify-between gap-2 rounded-xl bg-panel px-2 py-2 lg:px-4">
        <div className="flex flex-wrap items-center gap-2 text-xs max-lg:contents">
          <Sunrise className="hidden h-4 w-4 text-gold lg:block" />


          <AuctionDatePicker
            availableDates={availableDates}
            selectedDate={selectedDate}
            fallbackDate={tradeDate || latestDate}
            onSelectDate={(nextDate) => {
              setAllMarketCount(0);
              setSelectedSector(null);
              setSelectedDate(nextDate);
            }}
          />

          <span
            className={`rounded-lg px-2 py-0.5 text-[10.5px] max-lg:order-3 font-semibold ${
              isReplay
                ? "border-purpleWarn/45 bg-purpleWarn/15 text-purpleWarn"
                : matrix?.phase === "CANCELABLE_0915_0920"
                  ? "border-down/50 bg-down/15 text-down"
                  : matrix?.phase === "FROZEN_0925"
                    ? "border-up/45 bg-up/15 text-up"
                    : "border-gold/45 bg-gold/15 text-gold"
            }`}
          >
            {matrix?.phase_label || (noSnapshot?"竞价记录待补充":"正在读取竞价…")}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          {stale && <span role="status" className="text-gold">更新中断，显示上次记录</span>}
          {hasStats && outcomes && <div className="hidden items-center gap-4 text-xs text-ink2 xl:flex">
            <span title={[outcomes.first_date,outcomes.last_date].filter(Boolean).join(" 至 ")}>近 {outcomes.actual_days ?? outcomes.days} 个样本日 <b className="font-mono-num text-ink1">{outcomes.total}</b> 笔</span>
            <span title="当日封住涨停，或次日最高涨幅达到 5%，或次日收涨至少 4%。仅统计已取得次日收盘的记录">强势占比 <b className="font-mono-num text-gold">{fmtPct(outcomes.big_meat_rate, 1, false)}</b></span>
            <span>开盘至收盘 <b className="font-mono-num text-ink1">{fmtPct(outcomes.avg_t0_o2c)}</b></span>
            <span>次日收盘 <b className="font-mono-num text-ink1">{fmtPct(outcomes.avg_t1_close)}</b></span>
          </div>}

          <button
            type="button"
            disabled={loading}
            onClick={() => {comparison.refresh(); void fetchMatrix(strategyFilter, selectedDate, selectedSector);}}
            className="flex items-center gap-1 rounded-lg bg-subtle px-2 py-1 text-ink1 hover:border-optic/60"
          >
            <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
            刷新
          </button>

          {tradeDate && <AuctionScenarioDialog key={accountDay} day={tradeDate}
            anchors={[...(matrix?.locked_limit_bellwethers??[]),...(matrix?.candidates??[]),...(comparison.book?.items??[])]}/>}
          {authUser?.role === "admin" && matrix && !isReplay && cnSession(new Date()).minute>=565 && cnSession(new Date()).state==="trading" && (
            <button
              type="button"
              disabled={runningManual}
              onClick={() => void handleManualRun()}
              className="flex items-center gap-1 rounded bg-gold px-2 py-1 font-semibold text-slate-950 hover:opacity-90 disabled:opacity-50"
            >
              <Play className="h-3 w-3" />
              {runningManual ? "重算中..." : "手动定格"}
            </button>
          )}
        </div>
      </div>

      <AuctionExpectations {...comparison} inspect={inspect}/>

      {noSnapshot ? (
        <section role="status" className="pgc-surface mt-2 flex min-h-48 flex-1 overflow-auto flex-col items-center justify-center gap-4 p-5 text-center">
          <Sunrise size={28} className="text-gold" strokeWidth={1.6}/>
          <h2 className="font-semibold">{matrix ? "这一天还没有可核对的竞价记录" : "暂时无法读取该日竞价"}</h2>
          <p className="max-w-sm text-xs leading-6 text-ink2">需要同日撮合价、竞价量和成交额才能核对。你可以先从日线回看板块表现。</p>
          <div className="flex flex-wrap justify-center gap-2">
            {selectedDate && <button className="desk-button" onClick={() => setSelectedDate("")}>回到最新竞价</button>}
            {mostRecent && <button className="desk-button" onClick={() => setSelectedDate(mostRecent.trade_date)}>
              查看 <time>{mostRecent.trade_date}</time> 竞价</button>}
            <Link className="desk-button bg-subtle" href={withFilters("/theme",{day:tradeDate})}>板块热力图</Link>
            <Link className="desk-button replay-entry" href={withFilters("/replay", {day:tradeDate})}>强弱回放</Link>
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
            {small ? (<details key={selectedSector || "all"} className="rounded-xl bg-panel text-xs">
              <summary className="cursor-pointer py-3 pl-3 text-ink2">
                {activeSectorName || "按板块筛选"} · {matrix?.sector_board.length || 0} 个方向
              </summary>
              {board}
            </details>) : board}

            <section className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-app">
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
              <AuctionCandidateCards key={accountDay+":"+matrix?.is_frozen+":"+matrix?.phase}
                strategyFilter={strategyFilter}
                onChangeStrategyFilter={setStrategyFilter}
                selectedSectorName={activeSectorName}
                onClearSector={() => setSelectedSector(null)}
                strategyCounts={matrix?.strategy_counts ?? {}}
                candidates={matrix?.candidates ?? []}
                tradeDate={matrix?.trade_date ?? ""}
                isHistoricalReplay={isReplay}
                preview={matrix?.phase==="PREVIEW_0920_0925"}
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
  );
}

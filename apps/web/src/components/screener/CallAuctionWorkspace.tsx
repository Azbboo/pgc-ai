"use client";

import { useEffect, useState } from "react";
import { EmptyState } from "@/components/shared/EmptyState";
import { InfoTip } from "@/components/shared/InfoTip";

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
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { Play, RefreshCw, Sunrise, X } from "lucide-react";
import { TableRowsSkeleton } from "@/components/shared/SkeletonLoader";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { FetchingBar } from "@/components/shared/FetchingBar";
import type { AuctionCandidateItem, AuctionStrategyFilter } from "@/types/callAuction";
import { auctionFilters } from "@/lib/screenerQueries";
import { AuctionCandidateCards } from "./AuctionCandidateCards";
import { AuctionAiBadge } from "./AuctionAiBadge";
import { AuctionDatePicker } from "./AuctionDatePicker";
import { AuctionSectorBoard } from "./AuctionSectorBoard";
import { AuctionSectorDiagnosisBar } from "./AuctionSectorDiagnosisBar";
import { AuctionTailBadge } from "./AuctionTailBadge";
import { AuctionWindVaneStrip } from "./AuctionWindVaneStrip";
import {
  HISTORICAL_LEGACY_LABEL, auctionRowActionSnapshot, canRunLiveAuctionActions, isValidIsoDay,
  matchesAuctionRowSnapshot, resolveAuctionPlanSource,
} from "./auctionPresentation";
import {
  OBSERVATION_FILTERS, V5_BIG_MEAT_TIP, V6_BIG_MEAT_TIP, displayStockName, isObservationOnlyDay,
  isWarningsOnlyDay, observationCategoryLabel, resolveEmptySnapshotNotice, resolveOutcomeDisplay,
  resolveScorerVersion, summarizeObservations, type ObservationCategory,
} from "./auctionTableHelpers";

interface CallAuctionWorkspaceProps {
  poolToggle?: React.ReactNode;
  selectedDate: string;
  setSelectedDate: (next: string) => void;
  onSelectStock: (symbol: string) => void;
  onAddToPool: (symbol: string, stratLabel: string, sourceStrategy?: string) => void;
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
  const [obsFilter, setObsFilter] = useState<ObservationCategory>("all");
  const {
    availableDates, latestDate, matrix, allMarketCount, changing, fetching, outcomes,
    sectorHistory, sectorHistoryLoading, stale, hasError, liveActionsEnabled, verifyLiveCandidate,
    loading, runningManual, fetchMatrix, handleManualRun,
  } = useAuctionMatrix(selectedDate, selectedSector, strategyFilter);
  const today = shanghaiDay();
  const validMatrixDay = isValidIsoDay(matrix?.trade_date) ? matrix.trade_date : "";
  const tradeDate = validMatrixDay || selectedDate || (!loading && !matrix ? today : "");
  const isHistoricalDate = Boolean(selectedDate || matrix?.is_historical_replay || (validMatrixDay && validMatrixDay !== today));
  const scorerVersion = matrix ? resolveScorerVersion(matrix) : null;
  const isLegacyV5 = Boolean(matrix && matrix.scorer_version !== "v6");
  const isReplay = isHistoricalDate || isLegacyV5;
  const liveActions = liveActionsEnabled ?? canRunLiveAuctionActions({
    matrix, expectedDate: selectedDate || today, isHistoricalView: isHistoricalDate,
    isPlaceholderData: Boolean(changing), isError: Boolean(stale || hasError),
  });
  useEffect(() => { setObsFilter("all"); }, [selectedDate, tradeDate, scorerVersion]);
  const comparison = useAuctionPlan(tradeDate, isReplay || !liveActions);
  const outcomeView = resolveOutcomeDisplay(matrix, outcomes);
  const observationItems = matrix?.observation_items ?? [];
  const observationOnly = isObservationOnlyDay(matrix);
  const warningsOnly = isWarningsOnlyDay(matrix);
  const obsSummary = summarizeObservations(observationItems, obsFilter);
  const showObservationPanel = observationItems.length > 0 || observationOnly || (scorerVersion === "v6" && !warningsOnly);
  const bigMeatRuleText = scorerVersion === "v6" ? V6_BIG_MEAT_TIP : V5_BIG_MEAT_TIP;
  const accountDay = tradeDate + ":" + (hidePersonal ? "private" : (authUser?.user_id ?? "guest"));
  const inspect = (symbol: string) => (isHistoricalDate && tradeDate ? router.push(replayStock(symbol, tradeDate)) : onSelectStock(symbol));
  const isLiveNow = () => !selectedDate && isValidIsoDay(validMatrixDay) && validMatrixDay === shanghaiDay();
  const verifyTactical = (item: AuctionCandidateItem) => {
    if (!liveActions || !isLiveNow()) return false;
    const snap = auctionRowActionSnapshot(item);
    if (!snap) return false;
    return Boolean(
      verifyLiveCandidate
        ? verifyLiveCandidate(snap.symbol, snap)
        : (matrix?.candidates ?? []).find((c) => matchesAuctionRowSnapshot(c, snap))
    );
  };
  const handleAddToPool = (symbol: string, _stratLabel: string, sourceStrategy?: string, anchorPrice?: number | null) => {
    if (!liveActions || !isLiveNow()) return;
    const expected = {
      ...(sourceStrategy ? { sourceStrategy } : {}),
      ...(anchorPrice !== undefined ? { anchorPrice } : {}),
    };
    const cand = verifyLiveCandidate
      ? verifyLiveCandidate(symbol, expected)
      : (matrix?.candidates ?? []).find((c) => matchesAuctionRowSnapshot(c, { symbol, ...expected }));
    const source = cand ? resolveAuctionPlanSource(cand) : null;
    if (!source) return;
    onAddToPool(symbol, source.sourceTag, source.sourceStrategy);
  };
  const activeSectorObj = selectedSector
    ? ((matrix?.sector_board ?? []).find((s) => s.theme_code === selectedSector || s.theme_name === selectedSector) ?? null)
    : null;
  const activeSectorName = selectedSector ? activeSectorObj?.theme_name || sectorHistory?.theme_name || selectedSector : null;

  const hasAvailableStockDay = Boolean(
    matrix && availableDates.some((d) => d.trade_date === matrix.trade_date && d.stock_count > 0)
  );
  const emptySnapshot = !loading ? resolveEmptySnapshotNotice(matrix, hasAvailableStockDay, selectedSector) : null;
  const noSnapshot = Boolean(emptySnapshot);
  const mostRecent = availableDates.find((d) => d.stock_count > 0 && d.trade_date !== matrix?.trade_date);
  const phaseTone = isReplay ? "border-purpleWarn/45 bg-purpleWarn/15 text-purpleWarn"
    : matrix?.phase === "CANCELABLE_0915_0920" ? "border-down/50 bg-down/15 text-down"
    : matrix?.phase === "FROZEN_0925" ? "border-up/45 bg-up/15 text-up" : "border-gold/45 bg-gold/15 text-gold";
  const board = (
    <AuctionSectorBoard sectors={matrix?.sector_board ?? []} selectedSector={selectedSector}
      allCandidateCount={allMarketCount || (matrix?.strategy_counts?.all ?? 0)} onSelectSector={setSelectedSector} />
  );
  return (
    <div className="relative flex min-h-0 min-w-0 flex-1 flex-col bg-app lg:overflow-hidden">
      <FetchingBar active={fetching || sectorHistoryLoading} />
      <div className="pgc-workspace-bar justify-between">
        <div className="flex flex-wrap items-center gap-2 text-xs max-lg:contents">
          <Sunrise className="hidden h-4 w-4 text-gold lg:block" />
          <AuctionDatePicker availableDates={availableDates} selectedDate={selectedDate} fallbackDate={tradeDate || latestDate}
            onSelectDate={(nextDate) => { setSelectedSector(null); setObsFilter("all"); setSelectedDate(nextDate); }} />
          <span className={`font-mono-num tabular-nums rounded-subtle px-2 py-0.5 text-[11px] max-lg:order-3 font-semibold ${phaseTone}`}>
            {matrix?.phase_label || (noSnapshot ? "竞价记录待补充" : "正在读取竞价…")}
          </span>
          {isLegacyV5 ? (
            <span role="status" data-legacy-readonly="true" className="rounded-subtle border border-purpleWarn/45 bg-purpleWarn/15 px-2 py-0.5 text-[11px] font-semibold text-purpleWarn max-lg:order-3">
              {HISTORICAL_LEGACY_LABEL}
            </span>
          ) : (
            <AuctionAiBadge status={matrix?.ai_status} label={matrix?.ai_status_label} />
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          {poolToggle}
          {stale && <span role="status" className="text-gold">更新中断，显示上次记录</span>}
          {outcomeView && (outcomeView.hasSamples || outcomeView.version === "v6") && (
            <div data-scorer-version={outcomeView.version} className="hidden items-center gap-3 text-xs text-ink2 xl:flex">
              {outcomeView.hasSamples ? (
                <>
                  <span title={outcomeView.rangeTitle}>
                    {isReplay ? "最近已结样本 · " : ""}近 <span className="font-mono-num tabular-nums">{outcomeView.days}</span> 个样本日 <b className="font-mono-num tabular-nums text-ink1">{outcomeView.total}</b> 笔
                  </span>
                  <span className="inline-flex items-center">
                    强势占比 <b className="font-mono-num tabular-nums text-gold">{fmtPct(outcomeView.bigMeatRate, 1, false)}</b>
                    <InfoTip label="强势占比口径" content={outcomeView.bigMeatTip} />
                  </span>
                  {outcomeView.avgT0Close != null && (
                    <span>开盘至收盘 <b className="font-mono-num tabular-nums text-ink1">{fmtPct(outcomeView.avgT0Close)}</b></span>
                  )}
                  <span>{outcomeView.t1Label} <b className="font-mono-num tabular-nums text-ink1">{fmtPct(outcomeView.avgT1Close)}</b></span>
                </>
              ) : (
                <span className="inline-flex items-center gap-1" title={outcomeView.rangeTitle}>
                  强势统计 <b className="font-mono-num tabular-nums text-ink1">0 样本</b> · 待沉淀
                  <InfoTip label="强势占比口径" content={outcomeView.bigMeatTip} />
                </span>
              )}
            </div>
          )}

          <button type="button" disabled={fetching} onClick={() => { comparison.refresh(); void fetchMatrix(); }}
            className="flex items-center gap-1 rounded-subtle border border-hairline bg-panel px-2 py-1 text-ink1 hover:border-optic/60">
            <RefreshCw className={`h-3 w-3 ${fetching ? "animate-spin" : ""}`} />刷新
          </button>

          {tradeDate && liveActions && (
            <AuctionScenarioDialog key={accountDay} day={tradeDate}
              anchors={[...(matrix?.locked_limit_bellwethers ?? []), ...(matrix?.candidates ?? []), ...(comparison.book?.items ?? [])]} />
          )}
          {authUser?.role === "admin" && matrix && !selectedDate && validMatrixDay === today && cnSession(new Date()).minute >= 565 && cnSession(new Date()).state === "trading" && (
            <button type="button" disabled={runningManual || !liveActions}
              title={liveActions ? "触发当日竞价定格与核对" : "当前批次仅只读，不可触发重算"}
              onClick={() => { if (liveActions) void handleManualRun(); }}
              className="flex items-center gap-1 rounded-subtle bg-gold px-2 py-1 font-semibold text-[var(--gold-ink)] hover:brightness-105 disabled:opacity-50">
              <Play className="h-3 w-3" />{runningManual ? "重算中..." : "手动定格"}
            </button>
          )}
        </div>
      </div>

      <div className="contents" inert={changing}>
        <AuctionExpectations {...comparison} inspect={inspect} />

        {emptySnapshot ? (
          <section role="status" data-display-state={emptySnapshot.state} className="pgc-surface mt-2 flex min-h-48 flex-1 overflow-auto flex-col items-center justify-center gap-3 p-4 text-center">
            {isLegacyV5 && strategyFilter === "r08_weak_to_strong" && (
              <button type="button" onClick={() => setStrategyFilter("all")} title="点击清除历史弱转强筛选"
                className="flex items-center gap-1 rounded-md border border-optic/50 bg-optic/10 px-2.5 py-1 text-xs font-semibold text-optic hover:border-optic">
                <span>历史弱转强筛选</span><X className="h-3.5 w-3.5" />
              </button>
            )}
            <EmptyState title={emptySnapshot.title} icon={<Sunrise size={16} />}
              action={selectedDate ? <button className="desk-button" onClick={() => setSelectedDate("")}>回到最新竞价</button> : undefined} />
            {emptySnapshot.description && <p className="max-w-md text-xs text-ink2">{emptySnapshot.description}</p>}
            <div className="flex flex-wrap justify-center gap-2">
              {mostRecent && (
                <button className="desk-button" onClick={() => setSelectedDate(mostRecent.trade_date)}>
                  查看 <time className="font-mono-num tabular-nums">{mostRecent.trade_date}</time> 竞价
                </button>
              )}
              <Link className="desk-button bg-subtle" href={withFilters("/theme", { day: tradeDate })}>市场全景</Link>
              <Link className="desk-button bg-subtle" href="/trade?tab=plan">今日预案</Link>
            </div>
          </section>
        ) : loading && !matrix ? (
          <div className="p-4"><TableRowsSkeleton rows={8} cols={6} /></div>
        ) : (
          <>
            {matrix && scorerVersion && (
              <div data-big-meat-rule={scorerVersion} className="mt-1.5 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 rounded-subtle border border-hairline bg-panel/70 px-3 py-1.5 text-[11px] text-ink2">
                <span className="min-w-0 break-words">
                  <b className="text-ink1">{scorerVersion === "v6" ? "强势口径" : "历史口径"}</b>：{bigMeatRuleText}
                </span>
                {outcomeView && (
                  <span className="font-mono-num tabular-nums shrink-0 xl:hidden">
                    {outcomeView.hasSamples
                      ? `${isReplay ? "最近已结样本 " : "样本 "}${outcomeView.total} 笔 · 强势 ${fmtPct(outcomeView.bigMeatRate, 1, false)} · ${outcomeView.t1Label} ${fmtPct(outcomeView.avgT1Close)}`
                      : "强势统计 0 样本 · 待沉淀"}
                  </span>
                )}
              </div>
            )}
            <AuctionWindVaneStrip bellwethers={matrix?.locked_limit_bellwethers ?? []} nuclearWarnings={matrix?.nuclear_warnings ?? []}
              overheatWarnings={matrix?.overheat_warnings ?? []} onSelectStock={inspect} />

            <div className="pgc-section-row pgc-auction flex min-h-0 flex-none flex-col lg:flex-1 lg:flex-row lg:overflow-hidden">
              {small ? (
                <details key={selectedSector || "all"} className="rounded-subtle border border-hairline bg-panel text-xs">
                  <summary className="cursor-pointer py-2 pl-3 text-ink2">
                    {activeSectorName || "按板块筛选"} · <span className="font-mono-num tabular-nums">{matrix?.sector_board.length || 0}</span> 个方向
                  </summary>
                  {board}
                </details>
              ) : board}

              <section className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-subtle border border-hairline bg-panel">
                {selectedSector && (
                  <AuctionSectorDiagnosisBar key={selectedSector} sector={activeSectorObj} fallbackName={activeSectorName || selectedSector}
                    sectorHistory={sectorHistory} sectorHistoryLoading={sectorHistoryLoading} onClearSector={() => setSelectedSector(null)} />
                )}
                {observationOnly && (
                  <div role="status" data-observation-only="true" className="mx-3 mt-2 rounded-subtle border border-gold/40 bg-gold/10 px-3 py-2 text-xs text-ink1">
                    <b>本日仅有观察/题材展示，无主池可恢复冻结原件</b>
                    <p className="mt-0.5 text-[11px] text-ink2">当日未生成 09:25 主池定格候选与一字风向标原件，不展示占位股；请参考左侧题材与下方独立只读观察区。</p>
                  </div>
                )}
                <AuctionCandidateCards
                  key={accountDay + ":" + (scorerVersion ?? "pending") + ":" + matrix?.is_frozen + ":" + matrix?.phase + ":" + (matrix?.display_state ?? "")}
                  scorerVersion={scorerVersion ?? "v5"} liveActionsEnabled={liveActions} onVerifyTactical={verifyTactical}
                  strategyFilter={strategyFilter} onChangeStrategyFilter={setStrategyFilter} selectedSectorName={activeSectorName}
                  onClearSector={() => setSelectedSector(null)} strategyCounts={matrix?.strategy_counts ?? {}} candidates={matrix?.candidates ?? []}
                  tradeDate={matrix?.trade_date ?? ""} isHistoricalReplay={isReplay} preview={matrix?.phase === "PREVIEW_0920_0925"}
                  emptyNotice={
                    observationOnly
                      ? "本日无主池可恢复冻结原件，仅展示观察与题材资料"
                      : warningsOnly
                        ? "当日暂无入选主池标的，请查看上方风向预警"
                        : null
                  }
                  plans={comparison.plans} pool={comparison.pool} onSelectStock={inspect} onAddToPool={handleAddToPool}
                />
                {showObservationPanel && (
                  <section aria-label="独立只读观察区" data-observation-panel="true" className="max-h-52 shrink-0 overflow-auto border-t border-hairline bg-rail/70 px-3 py-2 text-[11px]">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-semibold text-ink1">独立只读观察区</span>
                        <span className="rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">仅观察 · 不入主池</span>
                        <span className="font-mono-num tabular-nums text-[10px] text-ink2">
                          观察 <b className="text-ink1">{obsSummary.counts.all}</b> 只
                          {obsSummary.avgAucChg != null && ` · 均竞价 ${fmtPct(obsSummary.avgAucChg)} · 高开 ${obsSummary.positiveCount} 只`}
                        </span>
                      </div>
                      <div role="group" aria-label="观察区筛选" className="flex flex-wrap gap-1">
                        {OBSERVATION_FILTERS.map((f) => (
                          <button key={f.key} type="button" aria-pressed={obsFilter === f.key} onClick={() => setObsFilter(f.key)}
                            className={`rounded px-1.5 py-0.5 text-[10px] ${obsFilter === f.key ? "bg-optic/15 font-semibold text-optic" : "bg-subtle text-ink2 hover:text-ink1"}`}>
                            {f.label} <span className="font-mono-num tabular-nums">{obsSummary.counts[f.key]}</span>
                          </button>
                        ))}
                      </div>
                    </div>
                    {obsSummary.filtered.length === 0 ? (
                      <p className="py-2 text-center text-[11px] text-ink2">
                        {obsSummary.counts.all === 0 ? "本日暂无低开防核、北交所30cm或板块补充观察标的" : "当前筛选下暂无观察标的"}
                      </p>
                    ) : (
                      <div className="mt-1.5 grid grid-cols-1 gap-1.5 sm:grid-cols-2 xl:grid-cols-3">
                        {obsSummary.filtered.map((item) => (
                          <div key={item.symbol} data-observation-symbol={item.symbol} className="flex min-w-0 items-center justify-between gap-2 rounded-subtle border border-hairline bg-panel px-2 py-1.5">
                            <div className="min-w-0">
                              <div className="flex flex-wrap items-center gap-1">
                                <span className="rounded bg-subtle px-1 py-0.5 text-[10px] text-ink2">{observationCategoryLabel(item)}</span>
                                <button type="button" onClick={() => inspect(item.symbol)} className="truncate font-semibold text-ink1 hover:text-optic">
                                  {displayStockName(item)}
                                </button>
                                <span className="font-mono-num tabular-nums text-[10px] text-ink2">{item.code}</span>
                              </div>
                              <div className="mt-0.5 flex flex-wrap items-center gap-1 text-[10px] text-ink2">
                                {item.sector_name && <span>{item.sector_name}</span>}
                                <AuctionTailBadge item={item} />
                              </div>
                            </div>
                            <div className="font-mono-num tabular-nums shrink-0 text-right text-[10px]">
                              <div className="font-semibold text-ink1">{fmtPrice(item.m_price > 0 ? item.m_price : null)}</div>
                              <div className={item.auc_pct_chg >= 0 ? "text-up" : "text-down"}>{fmtPct(item.auc_pct_chg)}</div>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </section>
                )}
              </section>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

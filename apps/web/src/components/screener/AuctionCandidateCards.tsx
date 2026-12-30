"use client";

import { useSmallWorkspace } from "@/hooks/useNarrowScreen";
import { AuctionPhoneList } from "./AuctionPhoneList";
import { AuctionFilters } from "./AuctionFilters";
import { partitionCandidates, type PlanGroup } from "./auctionPlan";
import { Fragment, useMemo, useState } from "react";
import { AlertTriangle, ArrowDown, ArrowUp, ChevronDown, ChevronRight, Plus } from "lucide-react";
import { useAuctionDetail } from "./useAuctionDetail";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { AuctionCandidateItem, AuctionScorerVersion, AuctionStrategyFilter } from "@/types/callAuction";
import { MiniAuctionSpark } from "./AuctionCharts";
import { AuctionStockDetailPanel } from "./AuctionStockDetailPanel";
import { AuctionTailBadge } from "./AuctionTailBadge";
import { AuctionTacticalLaunch } from "@/components/workstation/TacticalLaunch";
import { resolveAuctionPlanSource, resolveAuctionQuantScore } from "./auctionPresentation";
import {
  SEAL_LABELS,
  auctionStrategyLabels,
  displayStockName,
  mainPoolRankValue,
  resolveSectorStrengthScore,
  secondaryRiskReason,
  sectorGradeMeta,
  sortAuctionCandidates,
  verdictBadge,
  type AuctionSortKey,
} from "./auctionTableHelpers";

interface AuctionCandidateCardsProps {
  strategyFilter: AuctionStrategyFilter;
  onChangeStrategyFilter: (next: AuctionStrategyFilter) => void;
  selectedSectorName: string | null;
  onClearSector: () => void;
  strategyCounts: Record<string, number>;
  candidates: AuctionCandidateItem[];
  tradeDate: string;
  plans: Set<string> | null;
  pool: Set<string> | null;
  isHistoricalReplay: boolean;
  preview: boolean;
  scorerVersion?: AuctionScorerVersion;
  liveActionsEnabled?: boolean;
  onVerifyTactical?: (item: AuctionCandidateItem) => boolean;
  emptyNotice?: string | null;
  onSelectStock: (symbol: string) => void;
  onAddToPool: (symbol: string, stratLabel: string, sourceStrategy?: string) => void;
}

export function AuctionCandidateCards(props: AuctionCandidateCardsProps) {
  const { strategyFilter, onChangeStrategyFilter, selectedSectorName, onClearSector, strategyCounts } = props;
  const { candidates, tradeDate, plans, pool, isHistoricalReplay, preview, emptyNotice, onSelectStock, onAddToPool, onVerifyTactical } = props;
  const scorerVersion = props.scorerVersion ?? "v6";
  const liveActionsEnabled = props.liveActionsEnabled ?? (!isHistoricalReplay && scorerVersion === "v6");
  const small = useSmallWorkspace();
  const [group, setGroup] = useState<PlanGroup>("both");
  const [sortKey, setSortKey] = useState<AuctionSortKey>("score");
  const [sortAsc, setSortAsc] = useState(false);
  const { expandedSym, historyMap, traceMap, detailLoading, toggleExpand } = useAuctionDetail(tradeDate);

  const toggleSort = (key: AuctionSortKey) => {
    setSortAsc((ascending) => key === sortKey && !ascending);
    setSortKey(key);
  };

  const ordered = useMemo(() => sortAuctionCandidates(candidates, sortKey, sortAsc), [candidates, sortKey, sortAsc]);
  const partition = plans ? partitionCandidates(ordered, plans, group) : null;
  const sortedCandidates = partition?.rows ?? ordered;
  const reordered = sortKey !== "score" || sortAsc;
  const SortIcon = sortAsc ? ArrowUp : ArrowDown;
  const renderSortIcon = (key: AuctionSortKey) => (sortKey === key ? <SortIcon className="inline h-3 w-3 text-optic" /> : null);

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-panel">
      <AuctionFilters
        sortKey={sortKey}
        toggleSort={toggleSort}
        scorerVersion={scorerVersion}
        {...{ group, setGroup, partition, strategyCounts, strategyFilter, onChangeStrategyFilter, selectedSectorName, onClearSector }}
        total={sortedCandidates.length}
      />
      {sortedCandidates.length === 0 ? (
        <div className="m-3 rounded border border-dashed border-hairline px-4 py-10 text-center text-xs text-ink2">
          {partition && group !== "both" ? (
            <button className="desk-button" onClick={() => setGroup("both")}>
              这个分组暂无候选，查看全部
            </button>
          ) : (
            emptyNotice || "此策略暂无满足条件的竞价候选"
          )}
        </div>
      ) : small ? (
        <AuctionPhoneList
          tradeDate={tradeDate}
          items={sortedCandidates}
          plans={plans}
          pool={pool}
          scorerVersion={scorerVersion}
          liveActionsEnabled={liveActionsEnabled}
          onVerifyTactical={onVerifyTactical}
          historical={isHistoricalReplay}
          preview={preview}
          sortKey={sortKey}
          ascending={sortAsc}
          sort={toggleSort}
          expanded={expandedSym}
          toggle={toggleExpand}
          loading={detailLoading === tradeDate + ":" + expandedSym}
          history={historyMap[tradeDate + ":" + expandedSym] ?? null}
          trace={traceMap[tradeDate + ":" + expandedSym] ?? null}
          inspect={onSelectStock}
          add={onAddToPool}
        />
      ) : (
        <div className="min-h-0 flex-1 overflow-auto px-3 pb-3">
          <table className="w-full min-w-[600px] xl:min-w-[780px] border-collapse text-left text-[11px]">
            <thead className="sticky top-0 z-10 bg-panel">
              <tr className="text-[11px] text-ink2">
                <th className="py-2 pr-2 font-medium">标的 / 策略 / 板块 / 封单</th>
                {(
                  [
                    ["auc_pct_chg", preview ? "竞价预览" : "竞价撮合"],
                    ["cur_pct_chg", isHistoricalReplay ? "当日记录" : "日内报价"],
                    ["after_auc_pct", "相对竞价涨幅"],
                    ["auc_amt_yi", "竞价额 / 占昨量"],
                    [null, "近 5 次竞价"],
                    ["score", "综合评估"],
                  ] as const
                ).map(([key, label]) => (
                  <th
                    key={label}
                    aria-sort={key === sortKey ? (sortAsc ? "ascending" : "descending") : undefined}
                    className={"px-2 py-2 font-medium " + (key ? "text-right" : "hidden text-center xl:table-cell")}
                  >
                    {key ? (
                      <button className="hover:text-ink1" onClick={() => toggleSort(key)}>
                        {label} {renderSortIcon(key)}
                      </button>
                    ) : (
                      label
                    )}
                  </th>
                ))}
                <th className="whitespace-nowrap py-2 pl-2 text-right font-medium">操作</th>
              </tr>
            </thead>
            <tbody className="[&>tr:nth-child(even)]:bg-subtle/25">
              {sortedCandidates.map((item, idx) => {
                const stockName = displayStockName(item);
                const labels = auctionStrategyLabels(item, scorerVersion);
                const planSource = resolveAuctionPlanSource(item);
                const allowRowTactical = liveActionsEnabled && (Boolean(planSource) || (props.liveActionsEnabled === undefined && item.strategy_tags === undefined && !item.is_observation && !item.is_sector_supplement && item.verdict_tier !== "LOCKED_LIMIT"));
                const badge = verdictBadge(item, scorerVersion);
                const risk = secondaryRiskReason(item);
                const seal = SEAL_LABELS[item.seal_state] ?? SEAL_LABELS.none;
                const poolRank = mainPoolRankValue(item, scorerVersion);
                const isOpen = expandedSym === item.symbol;
                const cacheKey = `${tradeDate}:${item.symbol}`;
                const afterPct = item.after_auc_pct;
                const curPct = item.cur_pct_chg;
                const quantScore = resolveAuctionQuantScore(item);
                const scoreVal = Number.isFinite(item.dual_ai_prob) ? item.dual_ai_prob : quantScore;
                const secScore100 = resolveSectorStrengthScore({
                  strength_score: item.sector_strength_score,
                  sector_score: item.sector_score,
                });
                const secMeta = sectorGradeMeta(secScore100, item.sector_strength_grade);

                return (
                  <Fragment key={item.symbol}>
                    <tr
                      data-preview-symbol={item.symbol}
                      data-stock-name={stockName}
                      data-preview-day={isHistoricalReplay ? tradeDate : undefined}
                      onClick={() => void toggleExpand(item.symbol)}
                      className={`cursor-pointer transition-colors hover:bg-subtle/50 ${
                        isOpen ? "bg-optic/10" : item.is_sector_supplement ? "bg-subtle/20" : ""
                      }`}
                    >
                      <td className="min-w-[154px] py-2 pr-2">
                        <div className="flex items-start gap-1.5">
                          <button
                            aria-label={(isOpen ? "收起" : "展开") + stockName + "竞价轨迹"}
                            aria-expanded={isOpen}
                            className="mt-0.5 text-ink2 focus-visible:text-optic"
                          >
                            {isOpen ? <ChevronDown className="h-3.5 w-3.5 text-optic" /> : <ChevronRight className="h-3.5 w-3.5" />}
                          </button>
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-1.5">
                              {poolRank != null && (
                                <span
                                  data-main-pool-rank={poolRank}
                                  title="09:25 主池定格排名，切换排序或筛选不重算"
                                  className="font-mono-num tabular-nums rounded border border-hairline bg-subtle px-1 py-0.5 text-[10px] font-semibold text-ink1"
                                >
                                  主池#{poolRank}
                                </span>
                              )}
                              {poolRank != null && reordered && (
                                <span data-ui-order={idx + 1} title="当前排序展示次序" className="font-mono-num tabular-nums text-[10px] text-ink2">
                                  序{idx + 1}
                                </span>
                              )}
                              {pool?.has(item.symbol.toUpperCase()) && <span className="text-[10px] text-gold">当前在跟</span>}
                              {partition && (
                                <span className={plans?.has(item.symbol.toUpperCase()) ? "rounded bg-optic/10 px-1 text-optic" : "text-[10px] text-ink2"}>
                                  {plans?.has(item.symbol.toUpperCase()) ? "计划内" : "计划外"}
                                </span>
                              )}
                              <span className={`rounded border px-1 py-0.5 text-[11px] font-bold ${badge.cls}`}>{badge.label}</span>
                              <button
                                type="button"
                                data-preview-target
                                onClick={(e) => { e.stopPropagation(); onSelectStock(item.symbol); }}
                                className={`text-xs font-bold text-ink1 hover:text-optic ${item.name?.trim() ? "" : "font-mono-num tabular-nums"}`}
                              >
                                {stockName}
                              </button>
                              {stockName !== item.code && <span className="font-mono-num tabular-nums text-[10px] text-ink2">{item.code}</span>}
                              <span className={`font-mono-num tabular-nums rounded border px-1.5 py-0.5 text-[11px] font-semibold ${secMeta.badgeCls}`}>
                                {item.sector_name || "A股"} · {secMeta.grade} {secScore100}分
                              </span>
                              {item.seal_state !== "none" && (
                                <span className={`rounded px-1 py-0.5 text-[11px] font-semibold ${seal.cls}`}>{seal.label}</span>
                              )}
                            </div>
                            <div className="mt-1 flex flex-wrap items-center gap-1">
                              {labels.slice(0, 2).map((lbl) => (
                                <span key={lbl} className="rounded bg-optic/10 px-1 py-0.5 text-[11px] text-optic">{lbl}</span>
                              ))}
                              <AuctionTailBadge item={item} />
                              {risk && (
                                <span className="inline-flex items-center gap-0.5 text-[11px] text-down">
                                  <AlertTriangle className="h-3 w-3" />
                                  {risk}
                                </span>
                              )}
                            </div>
                          </div>
                        </div>
                      </td>

                      <td className="font-mono-num tabular-nums px-2 py-2 text-right">
                        <div className="font-semibold text-ink1">{fmtPrice(item.m_price > 0 ? item.m_price : null)}</div>
                        <div className={`text-[11px] font-bold ${item.auc_pct_chg >= 0 ? "text-up" : "text-down"}`}>
                          {fmtPct(item.m_price > 0 ? item.auc_pct_chg : null)}
                        </div>
                      </td>

                      <td className="font-mono-num tabular-nums px-2 py-2 text-right">
                        {item.quote_status === "PRE_OPEN" || item.cur_price == null || item.cur_price <= 0 || curPct == null ? (
                          <span className="text-[10px] text-ink2">{item.quote_status === "PRE_OPEN" ? "待开盘" : "缺报价"}</span>
                        ) : (
                          <>
                            <div className="font-semibold text-ink1">{fmtPrice(item.cur_price)}</div>
                            <span className="text-[10px] text-ink2">{item.quote_status === "CLOSED" ? "收盘" : item.quote_time || "日内记录"}</span>
                            <div className={`text-[11px] font-bold ${curPct >= 0 ? "text-up" : "text-down"}`}>{fmtPct(curPct)}</div>
                          </>
                        )}
                      </td>

                      <td className="font-mono-num tabular-nums px-2 py-2 text-right">
                        {afterPct == null ? (
                          <span className="text-[10px] text-ink2">--</span>
                        ) : (
                          <div>
                            <span className={`inline-block rounded px-1.5 py-0.5 text-[11px] font-bold ${afterPct >= 0 ? "bg-up/15 text-up" : "bg-down/15 text-down"}`}>
                              {fmtPct(afterPct)}
                            </span>
                            {item.high_from_auc_pct != null && item.low_from_auc_pct != null && (
                              <div className="mt-0.5 text-[11px] text-ink2">高{fmtPct(item.high_from_auc_pct)} / 低{fmtPct(item.low_from_auc_pct)}</div>
                            )}
                          </div>
                        )}
                      </td>

                      <td className="font-mono-num tabular-nums px-2 py-2 text-right">
                        <div className="text-ink1">{item.auc_amt_yi > 0 ? fmtPrice(item.auc_amt_yi) + "亿" : "待核"}</div>
                        <div className="text-[10px] text-ink2">占昨 {item.auc_to_pre_vol_pct > 0 ? fmtPct(item.auc_to_pre_vol_pct, 1, false) : "--"}</div>
                      </td>

                      <td className="hidden px-2 py-2 text-center xl:table-cell">
                        <MiniAuctionSpark points={item.spark_5d} />
                      </td>

                      <td className="font-mono-num tabular-nums px-2 py-2 text-right">
                        {item.is_sector_supplement ? (
                          <span className="text-[10px] text-ink2">第{item.peer_rank}名</span>
                        ) : (
                          <>
                            <div className="font-bold text-ink1">{scoreVal != null ? fmtPrice(scoreVal, 0) + "分" : "--"}</div>
                            <div className="text-[11px] text-ink2">量化 {quantScore != null ? fmtPrice(quantScore, 0) : "--"}</div>
                          </>
                        )}
                      </td>

                      <td className="py-2 pl-2 text-right">
                        <div className="flex flex-wrap items-center justify-end gap-1">
                          {allowRowTactical && (
                            <span onClickCapture={(e) => { if (!liveActionsEnabled || (onVerifyTactical && !onVerifyTactical(item))) { e.stopPropagation(); e.preventDefault(); } }}>
                              <AuctionTacticalLaunch item={item} />
                            </span>
                          )}
                          {isHistoricalReplay ? (
                            <button type="button" className="desk-button whitespace-nowrap text-optic" onClick={(e) => { e.stopPropagation(); onSelectStock(item.symbol); }}>
                              当日回放
                            </button>
                          ) : (
                            <button
                              type="button"
                              disabled={!liveActionsEnabled || !planSource}
                              title={!liveActionsEnabled ? "当前快照仅只读，暂不可加入待买预案" : undefined}
                              onClick={(e) => {
                                e.stopPropagation();
                                if (!liveActionsEnabled || !planSource || (onVerifyTactical && !onVerifyTactical(item))) return;
                                onAddToPool(item.symbol, planSource.sourceTag, planSource.sourceStrategy);
                              }}
                              className="inline-flex items-center gap-0.5 whitespace-nowrap rounded bg-optic px-2 py-1 text-[11px] font-semibold text-[var(--control-ink)] hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
                            >
                              <Plus className="h-3 w-3" />
                              待买预案
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>

                    {isOpen && (
                      <tr>
                        <td colSpan={8} className="p-0">
                          <AuctionStockDetailPanel
                            historical={isHistoricalReplay} canLaunchTactical={liveActionsEnabled && Boolean(planSource)} onBeforeTactical={onVerifyTactical}
                            item={item} history={historyMap[cacheKey] ?? null} trace={traceMap[cacheKey] ?? null} loading={detailLoading === cacheKey}
                          />
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

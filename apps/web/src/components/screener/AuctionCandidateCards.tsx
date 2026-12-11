"use client";

import { Fragment, useMemo, useState } from "react";
import { AlertTriangle, ArrowDown, ArrowUp, ChevronDown, ChevronRight, Plus, X } from "lucide-react";
import { callAuctionApi } from "@/lib/callAuctionApi";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { AuctionCandidateItem, AuctionStockHistoryPayload, AuctionStrategyFilter } from "@/types/callAuction";
import { MiniAuctionSpark } from "./AuctionCharts";
import { AuctionStockDetailPanel } from "./AuctionStockDetailPanel";
import { SEAL_LABELS, STRATEGY_PILLS, resolveSectorStrengthScore, sectorGradeMeta, sortAuctionCandidates, verdictBadge, type AuctionSortKey } from "./auctionTableHelpers";

interface AuctionCandidateCardsProps {
  strategyFilter: AuctionStrategyFilter;
  onChangeStrategyFilter: (next: AuctionStrategyFilter) => void;
  selectedSectorName: string | null;
  onClearSector: () => void;
  strategyCounts: Record<string, number>;
  candidates: AuctionCandidateItem[];
  tradeDate: string;
  isHistoricalReplay: boolean;
  onSelectStock: (symbol: string) => void;
  onAddToPool: (symbol: string, stratLabel: string) => void;
}

export function AuctionCandidateCards({
  strategyFilter,
  onChangeStrategyFilter,
  selectedSectorName,
  onClearSector,
  strategyCounts,
  candidates,
  tradeDate,
  isHistoricalReplay,
  onSelectStock,
  onAddToPool,
}: AuctionCandidateCardsProps) {
  const [sortKey, setSortKey] = useState<AuctionSortKey>("score");
  const [sortAsc, setSortAsc] = useState(false);
  const [expandedSym, setExpandedSym] = useState<string | null>(null);
  const [historyMap, setHistoryMap] = useState<Record<string, AuctionStockHistoryPayload>>({});
  const [traceMap, setTraceMap] = useState<Record<string, Record<string, unknown>>>({});
  const [detailLoading, setDetailLoading] = useState<string | null>(null);

  const toggleSort = (key: AuctionSortKey) => {
    if (sortKey === key) {
      setSortAsc((v) => !v);
    } else {
      setSortKey(key);
      setSortAsc(false);
    }
  };

  const sortedCandidates = useMemo(
    () => sortAuctionCandidates(candidates, sortKey, sortAsc),
    [candidates, sortKey, sortAsc],
  );

  const toggleExpand = async (symbol: string) => {
    if (expandedSym === symbol) {
      setExpandedSym(null);
      return;
    }
    setExpandedSym(symbol);
    const cacheKey = `${tradeDate}:${symbol}`;
    if (!historyMap[cacheKey]) {
      setDetailLoading(cacheKey);
      try {
        const [histRes, traceRes] = await Promise.all([
          callAuctionApi.getStockAuctionHistory(symbol, { trade_date: tradeDate, days: 10 }),
          callAuctionApi.getAuctionTraceDetail(symbol, tradeDate).catch(() => null),
        ]);
        setHistoryMap((prev) => ({ ...prev, [cacheKey]: histRes }));
        if (traceRes) setTraceMap((prev) => ({ ...prev, [cacheKey]: traceRes }));
      } catch {
        // Empty fallback renders gracefully inside detail panel
      } finally {
        setDetailLoading(null);
      }
    }
  };

  const renderSortIcon = (key: AuctionSortKey) =>
    sortKey === key ? (
      sortAsc ? (
        <ArrowUp className="inline h-3 w-3 text-optic" />
      ) : (
        <ArrowDown className="inline h-3 w-3 text-optic" />
      )
    ) : null;

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-panel">
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-hairline px-3 py-2">
        <div className="flex flex-wrap items-center gap-1.5">
          {STRATEGY_PILLS.map((pill) => {
            const active = strategyFilter === pill.key;
            const cnt = strategyCounts[pill.key] ?? 0;
            return (
              <button
                key={pill.key}
                type="button"
                onClick={() => onChangeStrategyFilter(pill.key)}
                className={`flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] transition-colors ${
                  active
                    ? "border-optic/60 bg-optic/15 font-bold text-optic"
                    : "border-hairline bg-subtle/50 text-ink2 hover:text-ink1"
                }`}
              >
                <span>{pill.label}</span>
                <span className="font-mono-num rounded bg-panel px-1 text-[10px] text-ink1">
                  {cnt}
                </span>
              </button>
            );
          })}
          {selectedSectorName && (
            <button
              type="button"
              onClick={onClearSector}
              title="点击清除板块筛选"
              className="flex items-center gap-1 rounded-md border border-gold/45 bg-gold/10 px-2 py-1 text-[10.5px] font-semibold text-gold hover:border-gold"
            >
              <span>含领涨补充</span>
              <X className="h-3 w-3" />
            </button>
          )}
        </div>
        <span className="font-mono-num text-[11px] text-ink2">
          共 <b className="text-ink1">{sortedCandidates.length}</b> 只 · 点击行展开分时与 10 日轨迹
        </span>
      </div>

      {sortedCandidates.length === 0 ? (
        <div className="m-3 rounded border border-dashed border-hairline px-4 py-12 text-center text-xs text-ink2">
          该战法窗口暂无满足量价与题材门槛的竞价候选股
        </div>
      ) : (
        <div className="min-h-0 flex-1 overflow-auto px-3 pb-3">
          <table className="w-full min-w-[780px] border-collapse text-left text-[11px]">
            <thead className="sticky top-0 z-10 bg-panel">
              <tr className="border-b border-hairline text-[10.5px] text-ink2">
                <th className="py-2 pr-2 font-medium">标的 / 策略 / 板块 / 封单</th>
                <th className="cursor-pointer px-2 py-2 text-right font-medium hover:text-ink1" onClick={() => toggleSort("auc_pct_chg")}>
                  09:25竞价 {renderSortIcon("auc_pct_chg")}
                </th>
                <th className="cursor-pointer px-2 py-2 text-right font-medium hover:text-ink1" onClick={() => toggleSort("cur_pct_chg")}>
                  {isHistoricalReplay ? "当日收盘" : "盘中实时"} {renderSortIcon("cur_pct_chg")}
                </th>
                <th className="cursor-pointer px-2 py-2 text-right font-medium hover:text-ink1" onClick={() => toggleSort("after_auc_pct")}>
                  相对竞价涨幅 {renderSortIcon("after_auc_pct")}
                </th>
                <th className="cursor-pointer px-2 py-2 text-right font-medium hover:text-ink1" onClick={() => toggleSort("auc_amt_yi")}>
                  竞价额 / 占昨量 {renderSortIcon("auc_amt_yi")}
                </th>
                <th className="px-2 py-2 text-center font-medium">近5日竞价</th>
                <th className="cursor-pointer px-2 py-2 text-right font-medium hover:text-ink1" onClick={() => toggleSort("score")}>
                  综合评估 {renderSortIcon("score")}
                </th>
                <th className="py-2 pl-2 text-right font-medium">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline/60">
              {sortedCandidates.map((item) => {
                const badge = verdictBadge(item);
                const seal = SEAL_LABELS[item.seal_state] ?? SEAL_LABELS.none;
                const isOpen = expandedSym === item.symbol;
                const cacheKey = `${tradeDate}:${item.symbol}`;
                const afterPct = item.after_auc_pct;
                const curPct = item.cur_pct_chg;
                const scoreVal = item.dual_ai_prob > 0 ? item.dual_ai_prob : item.hunter_score;
                const secScore100 = resolveSectorStrengthScore({
                  strength_score: item.sector_strength_score,
                  sector_score: item.sector_score,
                });
                const secMeta = sectorGradeMeta(secScore100, item.sector_strength_grade);

                return (
                  <Fragment key={item.symbol}>
                    <tr
                      onClick={() => void toggleExpand(item.symbol)}
                      className={`cursor-pointer transition-colors hover:bg-subtle/50 ${
                        isOpen ? "bg-optic/10" : item.is_sector_supplement ? "bg-subtle/20" : ""
                      }`}
                    >
                      <td className="py-2 pr-2">
                        <div className="flex items-start gap-1.5">
                          <span className="mt-0.5 text-ink2">
                            {isOpen ? <ChevronDown className="h-3.5 w-3.5 text-optic" /> : <ChevronRight className="h-3.5 w-3.5" />}
                          </span>
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className={`rounded border px-1 py-0.5 text-[9.5px] font-bold ${badge.cls}`}>
                                {badge.label}
                              </span>
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  onSelectStock(item.symbol);
                                }}
                                className="text-xs font-bold text-ink1 hover:text-optic"
                              >
                                {item.name}
                              </button>
                              <span className="font-mono-num text-[10px] text-ink2">{item.code}</span>
                              <span
                                className={`font-mono-num rounded border px-1.5 py-0.5 text-[9.5px] font-semibold ${secMeta.badgeCls}`}
                              >
                                {item.sector_name || "A股"} · {secMeta.grade} {secScore100}分
                              </span>
                              {item.seal_state !== "none" && (
                                <span className={`rounded px-1 py-0.5 text-[9.5px] font-semibold ${seal.cls}`}>
                                  {seal.label}
                                </span>
                              )}
                            </div>
                            <div className="mt-1 flex flex-wrap items-center gap-1">
                              {(item.strategy_labels || []).slice(0, 2).map((lbl) => (
                                <span key={lbl} className="rounded bg-optic/10 px-1 py-0.5 text-[9.5px] text-optic">
                                  {lbl}
                                </span>
                              ))}
                              {(item.chg_risk_flag || item.veto_reasons.length > 0) && (
                                <span className="inline-flex items-center gap-0.5 text-[9.5px] text-down">
                                  <AlertTriangle className="h-3 w-3" />
                                  {item.veto_reasons[0] || "高开防追风险"}
                                </span>
                              )}
                            </div>
                          </div>
                        </div>
                      </td>

                      <td className="font-mono-num px-2 py-2 text-right">
                        <div className="font-semibold text-ink1">{fmtPrice(item.m_price)}</div>
                        <div className={`text-[10.5px] font-bold ${item.auc_pct_chg >= 0 ? "text-up" : "text-down"}`}>
                          {fmtPct(item.auc_pct_chg)}
                        </div>
                      </td>

                      <td className="font-mono-num px-2 py-2 text-right">
                        {item.quote_status === "PRE_OPEN" || item.cur_price == null || curPct == null ? (
                          <span className="text-[10px] text-ink2">待开盘</span>
                        ) : (
                          <>
                            <div className="font-semibold text-ink1">{fmtPrice(item.cur_price)}</div>
                            <div className={`text-[10.5px] font-bold ${curPct >= 0 ? "text-up" : "text-down"}`}>
                              {fmtPct(curPct)}
                            </div>
                          </>
                        )}
                      </td>

                      <td className="font-mono-num px-2 py-2 text-right">
                        {afterPct == null ? (
                          <span className="text-[10px] text-ink2">--</span>
                        ) : (
                          <div>
                            <span
                              className={`inline-block rounded px-1.5 py-0.5 text-[11px] font-bold ${
                                afterPct >= 0 ? "bg-up/15 text-up" : "bg-down/15 text-down"
                              }`}
                            >
                              {fmtPct(afterPct)}
                            </span>
                            {item.high_from_auc_pct != null && item.low_from_auc_pct != null && (
                              <div className="mt-0.5 text-[9.5px] text-ink2">
                                高{fmtPct(item.high_from_auc_pct)} / 低{fmtPct(item.low_from_auc_pct)}
                              </div>
                            )}
                            {isHistoricalReplay && item.t1_close_pct != null && (
                              <div className={`text-[9.5px] ${item.t1_close_pct >= 0 ? "text-up" : "text-down"}`}>
                                次日 {fmtPct(item.t1_close_pct)}
                              </div>
                            )}
                          </div>
                        )}
                      </td>

                      <td className="font-mono-num px-2 py-2 text-right">
                        <div className="text-ink1">{item.auc_amt_yi.toFixed(2)}亿</div>
                        <div className="text-[10px] text-ink2">占昨 {item.auc_to_pre_vol_pct.toFixed(1)}%</div>
                      </td>

                      <td className="px-2 py-2 text-center">
                        <MiniAuctionSpark points={item.spark_5d} />
                      </td>

                      <td className="font-mono-num px-2 py-2 text-right">
                        {item.is_sector_supplement ? (
                          <span className="text-[10px] text-ink2">第{item.peer_rank}名</span>
                        ) : (
                          <>
                            <div className="font-bold text-up">{scoreVal.toFixed(0)}分</div>
                            <div className="text-[9.5px] text-ink2">猎手 {item.hunter_score.toFixed(0)}</div>
                          </>
                        )}
                      </td>

                      <td className="py-2 pl-2 text-right">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onAddToPool(item.symbol, item.strategy_labels[0] || "早盘竞价精选");
                          }}
                          className="inline-flex items-center gap-0.5 rounded bg-optic px-2 py-1 text-[10.5px] font-semibold text-slate-950 hover:opacity-90"
                        >
                          <Plus className="h-3 w-3" />
                          作战池
                        </button>
                      </td>
                    </tr>

                    {isOpen && (
                      <tr>
                        <td colSpan={8} className="p-0">
                          <AuctionStockDetailPanel
                            item={item}
                            history={historyMap[cacheKey] ?? null}
                            trace={traceMap[cacheKey] ?? null}
                            loading={detailLoading === cacheKey}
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

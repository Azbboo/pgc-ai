"use client";

import { useMemo } from "react";
import { History, ShieldAlert, X } from "lucide-react";
import { isRealizedBigLoss } from "@/lib/strategyOutcome";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/useTerminalStore";
import type {
  StrategyHistoryItem,
  StrategyHistorySummary,
  StrategyPerformancePayload,
} from "@/types/terminal";
import styles from "./StrategyHistoryTable.module.css";
import { pctTone } from "./strategyEvolutionUtils";

const exitLabels: Record<string, string> = {
  HARD_STOP: "盘中硬止损", BE_STOP: "保本防守离场", STRUCT_STOP: "收盘结构止损",
  TRAIL_TP: "分批后移动止盈", TIME: "周期到期兑现",
};

function awaitingEntry(item: StrategyHistoryItem) {
  return item.outcome_status === "UNBUYABLE" || (item.entry_mode === "NEXT_OPEN" && !((item.entry_close ?? 0) > 0));
}

function fmtOptPct(item: StrategyHistoryItem, val: number | null | undefined) {
  if (awaitingEntry(item)) return "—";
  if (val === null || val === undefined || !Number.isFinite(val)) return "—";
  return fmtPct(val);
}

interface StrategyHistoryTableProps {
  history: StrategyHistoryItem[];
  historySummary?: StrategyHistorySummary | null;
  perf: StrategyPerformancePayload | null;
  focusedStrategy: string;
  stageFilter: string;
  outcomeFilter: "ALL" | "WIN" | "BIG_MEAT" | "NOODLE";
  onChangeOutcomeFilter: (next: "ALL" | "WIN" | "BIG_MEAT" | "NOODLE") => void;
  onClearStageFilter: () => void;
  onClearAllFilters: () => void;
  onSelectStock: (symbol: string, openQuickView: boolean, queue?: QuickViewQueueContext) => void;
  onContextMenu: (ctx: { x: number; y: number; symbol: string; name: string }) => void;
}

const OUTCOME_FILTERS: Array<{
  id: "ALL" | "BIG_MEAT" | "WIN" | "NOODLE";
  label: string;
}> = [
  { id: "ALL", label: "全部" },
  { id: "BIG_MEAT", label: "吃大肉(≥3%)" },
  { id: "WIN", label: "平仓盈利" },
  { id: "NOODLE", label: "吃面复盘" },
];

export function StrategyHistoryTable({
  history,
  historySummary,
  perf,
  focusedStrategy,
  stageFilter,
  outcomeFilter,
  onChangeOutcomeFilter,
  onClearStageFilter,
  onClearAllFilters,
  onSelectStock,
  onContextMenu,
}: StrategyHistoryTableProps) {
  const focusedMeta = useMemo(
    () =>
      focusedStrategy !== "ALL"
        ? (perf?.leaderboard.find((x) => x.strategy_id === focusedStrategy && x.status === "ACTIVE") ??
          perf?.leaderboard.find((x) => x.strategy_id === focusedStrategy) ??
          null)
        : null,
    [focusedStrategy, perf?.leaderboard]
  );
  const isSplitTrail = Boolean(historySummary?.is_split_trail || focusedMeta?.exit_mode === "split_trail");
  const nextOpen = history.some((it) => it.entry_mode === "NEXT_OPEN");
  const showAuctionCols = Boolean(nextOpen || historySummary?.is_auction || focusedMeta?.is_auction_strategy);
  const showSplitCol = Boolean(
    isSplitTrail || showAuctionCols || history.some((x) => x.primary_pct !== undefined || x.is_auction || x.split_trail_ret_pct != null)
  );

  const stats = useMemo(() => {
    if (historySummary && historySummary.total >= history.length) {
      return {
        total: historySummary.total,
        shown: history.length,
        verified: historySummary.verified,
        winRate: historySummary.win_rate,
        avgPrimary: historySummary.avg_primary_pct,
        noodles: historySummary.noodles,
      };
    }
    const primary = (x: StrategyHistoryItem) => {
      if (awaitingEntry(x) || x.outcome_status === "PENDING") return null;
      if (x.primary_pct !== undefined) return x.primary_pct;
      if (isSplitTrail || x.is_auction || x.entry_mode === "NEXT_OPEN" || x.entry_mode === "AUCTION_OPEN") {
        return x.split_trail_ret_pct;
      }
      return x.split_trail_ret_pct ?? x.next_close_pct;
    };
    const verified = history.filter((x) => Number.isFinite(primary(x)));
    const n = verified.length;
    const primaryVals = verified.map((x) => primary(x) ?? 0);
    const wins = primaryVals.filter((v) => v > 0).length;
    const noodles = primaryVals.filter(isRealizedBigLoss).length;
    const avgPrimary = n > 0 ? primaryVals.reduce((s, v) => s + v, 0) / n : 0;
    return {
      total: history.length,
      shown: history.length,
      verified: n,
      winRate: n > 0 ? (wins / n) * 100 : 0,
      avgPrimary,
      noodles,
    };
  }, [history, historySummary, isSplitTrail]);

  const focusedLabel =
    focusedStrategy !== "ALL"
      ? perf?.leaderboard.find((x) => x.strategy_id === focusedStrategy)?.short_name || focusedStrategy
      : null;
  const stageLabel =
    stageFilter !== "ALL"
      ? perf?.emotion_stages.find((s) => s.key === stageFilter)?.label || stageFilter
      : null;

  function histQueue(day: string): QuickViewQueueContext {
    return {
      title: "策略回看 · " + day,
      day,
      items: history
        .filter((x) => x.trade_date === day)
        .map((x) => ({
          symbol: x.symbol,
          name: x.name,
          tag: x.strategy_name,
        })),
    };
  }

  return (
    <section className="panel-card rounded-[var(--desk-round)] border border-hairline bg-panel p-3">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="flex items-center gap-1.5 text-xs font-bold text-ink1">
            <History className="h-3.5 w-3.5 text-optic" />
            实盘兑现账单
          </span>
          <span className="font-mono-num tabular-nums text-[10.5px] text-ink2">
            共 <b className="text-ink1">{stats.total}</b> 笔
            {stats.total > stats.shown && <span>（展示近 {stats.shown} 笔）</span>}
            {stats.verified > 0 && (
              <>
                {" · "}
                {showSplitCol ? "策略平仓胜率" : "次日胜率"}{" "}
                <b className="text-ink1">{stats.winRate.toFixed(0)}%</b>
                {" · "}
                {showSplitCol ? "平仓均益" : "次日均益"}{" "}
                <b className={pctTone(stats.avgPrimary)}>
                  {fmtPct(stats.avgPrimary)}
                </b>
                {stats.noodles > 0 && (
                  <>
                    {" · "}大面 <b className="text-down">{stats.noodles}</b> 笔
                  </>
                )}
              </>
            )}
          </span>

          {focusedLabel && (
            <span className="rounded bg-optic/15 px-1.5 py-0.5 text-[10px] font-semibold text-optic">
              {focusedLabel}
            </span>
          )}
          {stageLabel && (
            <button
              type="button"
              onClick={onClearStageFilter}
              className="inline-flex items-center gap-0.5 rounded bg-gold/15 px-1.5 py-0.5 text-[10px] font-semibold text-gold hover:bg-gold/25"
            >
              情绪：{stageLabel}
              <X className="h-2.5 w-2.5" />
            </button>
          )}
          {(focusedStrategy !== "ALL" || stageFilter !== "ALL" || outcomeFilter !== "ALL") && (
            <button
              type="button"
              onClick={onClearAllFilters}
              className="text-[10px] text-ink2 hover:text-optic"
            >
              重置筛选
            </button>
          )}
        </div>

        <div className="flex items-center gap-0.5 rounded-md bg-subtle p-0.5 text-[10.5px]">
          {OUTCOME_FILTERS.map((f) => (
            <button
              key={f.id}
              type="button"
              onClick={() => onChangeOutcomeFilter(f.id)}
              className={`rounded px-2 py-0.5 font-medium transition-colors ${
                outcomeFilter === f.id ? "bg-panel font-semibold text-ink1" : "text-ink2 hover:text-ink1"
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>
      </div>

      <div className={`${styles.history} max-h-[460px] overflow-auto rounded-md border border-hairline`}>
        <table className="w-full min-w-[740px] text-left text-[11px]">
          <thead className="sticky top-0 z-10 border-b border-hairline bg-subtle text-[10px] text-ink2">
            <tr>
              <th className="px-2.5 py-2 font-medium">入选日 / 情绪</th>
              {focusedStrategy === "ALL" && <th className="px-2.5 py-2 font-medium">策略 / 等级</th>}
              <th className="px-2.5 py-2 font-medium">
                {nextOpen ? "标的 / 买入价" : showAuctionCols ? "标的 / 09:25 竞价价" : "标的 / 入选价"}
              </th>
              {showAuctionCols && <th className="px-2.5 py-2 text-right font-medium">买日溢价</th>}
              <th className="px-2.5 py-2 text-right font-medium">买后次日开盘</th>
              <th className="px-2.5 py-2 text-right font-medium">买后次日冲高</th>
              <th className="px-2.5 py-2 text-right font-medium">
                次日收盘
              </th>
              {showSplitCol && <th className="px-2.5 py-2 text-right font-medium">策略平仓</th>}
              <th className="px-2.5 py-2 text-right font-medium">3日收盘</th>
              <th className="px-2.5 py-2 text-right font-medium">5日收盘</th>
              <th className="px-2.5 py-2 font-medium">入选简评</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-hairline/70">
            {history.length === 0 ? (
              <tr>
                <td
                  colSpan={
                    8 +
                    (focusedStrategy === "ALL" ? 1 : 0) +
                    (showAuctionCols ? 1 : 0) +
                    (showSplitCol ? 1 : 0)
                  }
                  className="py-10 text-center text-ink2"
                >
                  当前筛选条件下暂无选股历史记录。
                </td>
              </tr>
            ) : (
              history.map((it) => (
                <tr
                  data-preview-symbol={it.symbol}
                  data-unfilled={awaitingEntry(it) || undefined}
                  data-stock-name={it.name}
                  data-preview-day={it.trade_date}
                  key={`${it.trade_date}-${it.strategy_id}-${it.symbol}`}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    onContextMenu({ x: e.clientX, y: e.clientY, symbol: it.symbol, name: it.name });
                  }}
                  className="transition-colors hover:bg-subtle/50"
                >
                  <td className="font-mono-num tabular-nums whitespace-nowrap px-2.5 py-1.5">
                    <span className="text-ink1">{it.trade_date.slice(5)}</span>
                    <span className="ml-1.5 rounded bg-subtle px-1 py-0.5 text-[9.5px] text-ink2">
                      {it.emotion_label}
                    </span>
                  </td>
                  {focusedStrategy === "ALL" && (
                    <td className={`${styles.strategy} whitespace-nowrap px-2.5 py-1.5`}>
                      <span className="font-semibold text-ink1">{it.strategy_name}</span>
                      <span className="ml-1 rounded bg-gold/15 px-1 text-[9.5px] font-bold text-gold">
                        {it.grade}
                      </span>
                    </td>
                  )}
                  <td className={`${styles.stock} whitespace-nowrap px-2.5 py-1.5`}>
                    <button
                      type="button"
                      data-preview-target
                      onClick={() => onSelectStock(it.symbol, true, histQueue(it.trade_date))}
                      className="font-bold text-ink1 hover:text-optic"
                    >
                      {it.name}
                    </button>
                    <span className="font-mono-num tabular-nums ml-1.5 text-[10px] text-ink2">
                      {it.outcome_status === "UNBUYABLE" ? "一字涨停未成交" : it.entry_close && it.entry_close > 0 ? fmtPrice(it.entry_close) : "待开盘"}
                    </span>
                    {it.entry_mode === "NEXT_OPEN" && (
                      <span className="ml-1 text-[10px] text-ink2" title="榜单公布后次日开盘买入，买后次日才可卖出">
                        次日开盘买点
                      </span>
                    )}
                    {(it.is_auction || it.entry_mode === "AUCTION_OPEN") && (
                      <span
                        title="按当日 09:25 集合竞价成交价计入成本"
                        className="ml-1 rounded bg-optic/15 px-1 py-0.5 text-[9px] font-semibold text-optic"
                      >
                        竞价买
                      </span>
                    )}
                    {focusedStrategy !== "ALL" && (
                      <span className="ml-1 rounded bg-gold/15 px-1 text-[9.5px] font-bold text-gold">
                        {it.grade}
                      </span>
                    )}
                    {!awaitingEntry(it) && it.outcome_status !== "PENDING" && isRealizedBigLoss(it.primary_pct ?? it.split_trail_ret_pct) && <ShieldAlert className="ml-1 inline h-3 w-3 text-down" />}
                  </td>
                  {showAuctionCols && (
                    <td data-label="买日溢价" className={`font-mono-num tabular-nums px-2.5 py-1.5 text-right ${pctTone(it.t0_o2c_pct)}`}>
                      {it.t0_o2c_pct !== null && it.t0_o2c_pct !== undefined ? fmtPct(it.t0_o2c_pct) : "--"}
                    </td>
                  )}
                  <td data-label="买后次日开盘" className={`font-mono-num tabular-nums px-2.5 py-1.5 text-right ${pctTone(it.next_open_pct)}`}>
                    {fmtOptPct(it, it.next_open_pct)}
                  </td>
                  <td data-label="买后次日冲高"
                    className={`font-mono-num tabular-nums px-2.5 py-1.5 text-right font-semibold ${pctTone(
                      it.next_high_pct
                    )}`}
                  >
                    {fmtOptPct(it, it.next_high_pct)}
                  </td>
                  <td data-label="次日收盘"
                    className={`font-mono-num tabular-nums px-2.5 py-1.5 text-right font-bold ${pctTone(
                      it.next_close_pct
                    )}`}
                  >
                    {fmtOptPct(it, it.next_close_pct)}
                  </td>
                  {showSplitCol && (
                    <td data-label="策略平仓"
                      className={`font-mono-num tabular-nums px-2.5 py-1.5 text-right font-bold ${pctTone(
                        it.split_trail_ret_pct
                      )}`}
                      title={exitLabels[it.exit_reason ?? ""] ?? "扣除交易费用后的平仓收益"}
                    >
                      {it.split_trail_ret_pct !== null && it.split_trail_ret_pct !== undefined
                        ? fmtPct(it.split_trail_ret_pct)
                        : awaitingEntry(it) ? "—" : "待平仓"}
                      {it.exit_trade_date && <span className="block text-[10px] text-ink2">{it.exit_trade_date}</span>}
                    </td>
                  )}
                  <td data-label="3日收盘" className={`font-mono-num tabular-nums px-2.5 py-1.5 text-right ${pctTone(it.t3_close_pct)}`}>
                    {fmtOptPct(it, it.t3_close_pct)}
                  </td>
                  <td data-label="5日收盘" className={`font-mono-num tabular-nums px-2.5 py-1.5 text-right ${pctTone(it.t5_close_pct)}`}>
                    {fmtOptPct(it, it.t5_close_pct)}
                  </td>
                  <td
                    className={`${styles.reason} max-w-[240px] truncate px-2.5 py-1.5 text-[10.5px] text-ink2`}
                    title={it.reason_brief}
                  >
                    {it.reason_brief}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}

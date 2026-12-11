"use client";

import { useMemo } from "react";
import { History, ShieldAlert, X } from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/useTerminalStore";
import type { StrategyHistoryItem, StrategyPerformancePayload } from "@/types/terminal";
import { pctTone } from "./strategyEvolutionUtils";

function fmtOptPct(val: number | null | undefined) {
  if (val === null || val === undefined || !Number.isFinite(val)) return "待次日";
  return fmtPct(val);
}

interface StrategyHistoryTableProps {
  history: StrategyHistoryItem[];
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
  { id: "WIN", label: "次日收红" },
  { id: "NOODLE", label: "吃面复盘" },
];

export function StrategyHistoryTable({
  history,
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
  const stats = useMemo(() => {
    const verified = history.filter(
      (x) => x.next_close_pct !== null && x.next_close_pct !== undefined && Number.isFinite(x.next_close_pct)
    );
    const n = verified.length;
    const wins = verified.filter((x) => (x.next_close_pct ?? 0) > 0).length;
    const noodles = verified.filter((x) => x.is_big_noodle).length;
    const avgNext = n > 0 ? verified.reduce((s, x) => s + (x.next_close_pct ?? 0), 0) / n : 0;
    return {
      total: history.length,
      verified: n,
      winRate: n > 0 ? (wins / n) * 100 : 0,
      avgNext,
      noodles,
    };
  }, [history]);

  const focusedLabel =
    focusedStrategy !== "ALL"
      ? perf?.leaderboard.find((x) => x.strategy_id === focusedStrategy)?.short_name || focusedStrategy
      : null;
  const stageLabel =
    stageFilter !== "ALL"
      ? perf?.emotion_stages.find((s) => s.key === stageFilter)?.label || stageFilter
      : null;

  const histQueue = useMemo<QuickViewQueueContext>(
    () => ({
      title: "选股历史验真队列",
      items: history.map((x) => ({
        symbol: x.symbol,
        name: x.name,
        tag: `${x.trade_date.slice(5)} ${x.strategy_name}`,
      })),
    }),
    [history]
  );

  return (
    <section className="panel-card p-3">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="flex items-center gap-1.5 text-xs font-bold text-ink1">
            <History className="h-3.5 w-3.5 text-optic" />
            实盘兑现账单
          </span>
          <span className="font-mono-num text-[10.5px] text-ink2">
            共 <b className="text-ink1">{stats.total}</b> 笔
            {stats.verified > 0 && (
              <>
                {" · "}次日胜率 <b className="text-ink1">{stats.winRate.toFixed(0)}%</b>
                {" · "}均益 <b className={pctTone(stats.avgNext)}>{fmtPct(stats.avgNext)}</b>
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

      <div className="max-h-[460px] overflow-auto rounded-md border border-hairline">
        <table className="w-full min-w-[740px] text-left text-[11px]">
          <thead className="sticky top-0 z-10 border-b border-hairline bg-subtle text-[10px] text-ink2">
            <tr>
              <th className="px-2.5 py-2 font-medium">入选日 / 情绪</th>
              {focusedStrategy === "ALL" && <th className="px-2.5 py-2 font-medium">策略 / 等级</th>}
              <th className="px-2.5 py-2 font-medium">标的 / 入选价</th>
              <th className="px-2.5 py-2 text-right font-medium">次日开盘</th>
              <th className="px-2.5 py-2 text-right font-medium">次日冲高</th>
              <th className="px-2.5 py-2 text-right font-medium">次日收盘</th>
              <th className="px-2.5 py-2 text-right font-medium">3日收盘</th>
              <th className="px-2.5 py-2 text-right font-medium">5日收盘</th>
              <th className="px-2.5 py-2 font-medium">入选简评</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-hairline/70">
            {history.length === 0 ? (
              <tr>
                <td colSpan={focusedStrategy === "ALL" ? 9 : 8} className="py-10 text-center text-ink2">
                  当前筛选条件下暂无选股历史记录。
                </td>
              </tr>
            ) : (
              history.map((it) => (
                <tr
                  key={`${it.trade_date}-${it.strategy_id}-${it.symbol}`}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    onContextMenu({ x: e.clientX, y: e.clientY, symbol: it.symbol, name: it.name });
                  }}
                  className="transition-colors hover:bg-subtle/50"
                >
                  <td className="font-mono-num whitespace-nowrap px-2.5 py-1.5">
                    <span className="text-ink1">{it.trade_date.slice(5)}</span>
                    <span className="ml-1.5 rounded bg-subtle px-1 py-0.5 text-[9.5px] text-ink2">
                      {it.emotion_label}
                    </span>
                  </td>
                  {focusedStrategy === "ALL" && (
                    <td className="whitespace-nowrap px-2.5 py-1.5">
                      <span className="font-semibold text-ink1">{it.strategy_name}</span>
                      <span className="ml-1 rounded bg-gold/15 px-1 text-[9.5px] font-bold text-gold">
                        {it.grade}
                      </span>
                    </td>
                  )}
                  <td className="whitespace-nowrap px-2.5 py-1.5">
                    <button
                      type="button"
                      onClick={() => onSelectStock(it.symbol, true, histQueue)}
                      className="font-bold text-ink1 hover:text-optic"
                    >
                      {it.name}
                    </button>
                    <span className="font-mono-num ml-1.5 text-[10px] text-ink2">
                      {fmtPrice(it.entry_close)}
                    </span>
                    {focusedStrategy !== "ALL" && (
                      <span className="ml-1 rounded bg-gold/15 px-1 text-[9px] font-bold text-gold">
                        {it.grade}
                      </span>
                    )}
                    {it.is_big_noodle && <ShieldAlert className="ml-1 inline h-3 w-3 text-down" />}
                  </td>
                  <td className={`font-mono-num px-2.5 py-1.5 text-right ${pctTone(it.next_open_pct)}`}>
                    {fmtOptPct(it.next_open_pct)}
                  </td>
                  <td
                    className={`font-mono-num px-2.5 py-1.5 text-right font-semibold ${pctTone(
                      it.next_high_pct
                    )}`}
                  >
                    {fmtOptPct(it.next_high_pct)}
                  </td>
                  <td
                    className={`font-mono-num px-2.5 py-1.5 text-right font-bold ${pctTone(
                      it.next_close_pct
                    )}`}
                  >
                    {fmtOptPct(it.next_close_pct)}
                  </td>
                  <td className={`font-mono-num px-2.5 py-1.5 text-right ${pctTone(it.t3_close_pct)}`}>
                    {fmtOptPct(it.t3_close_pct)}
                  </td>
                  <td className={`font-mono-num px-2.5 py-1.5 text-right ${pctTone(it.t5_close_pct)}`}>
                    {fmtOptPct(it.t5_close_pct)}
                  </td>
                  <td className="max-w-[240px] truncate px-2.5 py-1.5 text-[10.5px] text-ink2" title={it.reason_brief}>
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

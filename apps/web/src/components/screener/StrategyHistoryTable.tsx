"use client";

import { History, ShieldAlert } from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/useTerminalStore";
import type { StrategyHistoryItem, StrategyPerformancePayload } from "@/types/terminal";

function fmtOptPct(val: number | null | undefined) {
  if (val === null || val === undefined || !Number.isFinite(val)) return "待次日";
  return fmtPct(val);
}

function pctTone(val: number | null | undefined) {
  if (val === null || val === undefined || !Number.isFinite(val)) return "text-ink2";
  if (val > 0) return "text-up";
  if (val < 0) return "text-down";
  return "text-ink1";
}

interface StrategyHistoryTableProps {
  history: StrategyHistoryItem[];
  perf: StrategyPerformancePayload | null;
  focusedStrategy: string;
  stageFilter: string;
  outcomeFilter: "ALL" | "WIN" | "BIG_MEAT" | "NOODLE";
  onChangeOutcomeFilter: (next: "ALL" | "WIN" | "BIG_MEAT" | "NOODLE") => void;
  onClearFilters: () => void;
  onSelectStock: (symbol: string, openQuickView: boolean, queue?: QuickViewQueueContext) => void;
  onContextMenu: (ctx: { x: number; y: number; symbol: string; name: string }) => void;
}

export function StrategyHistoryTable({
  history,
  perf,
  focusedStrategy,
  stageFilter,
  outcomeFilter,
  onChangeOutcomeFilter,
  onClearFilters,
  onSelectStock,
  onContextMenu,
}: StrategyHistoryTableProps) {
  return (
    <section className="panel-card p-3">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="flex items-center gap-1.5 font-bold text-ink1">
            <History className="h-3.5 w-3.5 text-optic" />
            每日选股次日 / 多日真实兑现账单
          </span>
          {focusedStrategy !== "ALL" && (
            <span className="rounded bg-optic/15 px-1.5 py-0.5 text-[10px] font-semibold text-optic">
              已筛策略：{perf?.leaderboard.find((x) => x.strategy_id === focusedStrategy)?.short_name || focusedStrategy}
            </span>
          )}
          {stageFilter !== "ALL" && (
            <span className="rounded bg-gold/15 px-1.5 py-0.5 text-[10px] font-semibold text-gold">
              情绪：{perf?.emotion_stages.find((s) => s.key === stageFilter)?.label || stageFilter}
            </span>
          )}
          {(focusedStrategy !== "ALL" || stageFilter !== "ALL") && (
            <button
              type="button"
              onClick={onClearFilters}
              className="text-[10px] text-ink2 hover:text-optic"
            >
              清除筛选
            </button>
          )}
        </div>

        <div className="flex items-center gap-1 rounded bg-subtle p-0.5 text-[10.5px]">
          {[
            { id: "ALL" as const, label: "全部记录" },
            { id: "BIG_MEAT" as const, label: "吃大肉(≥3%)" },
            { id: "WIN" as const, label: "次日收红" },
            { id: "NOODLE" as const, label: "吃面复盘" },
          ].map((f) => (
            <button
              key={f.id}
              type="button"
              onClick={() => onChangeOutcomeFilter(f.id)}
              className={`rounded px-2 py-0.5 font-medium ${
                outcomeFilter === f.id ? "bg-panel font-semibold text-ink1" : "text-ink2 hover:text-ink1"
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>
      </div>

      <div className="max-h-72 overflow-auto rounded border border-hairline">
        <table className="w-full min-w-[760px] text-left text-[11px]">
          <thead className="sticky top-0 border-b border-hairline bg-subtle text-[10px] text-ink2">
            <tr>
              <th className="px-2.5 py-1.5 font-medium">入选日 / 情绪</th>
              <th className="px-2.5 py-1.5 font-medium">策略 / 等级</th>
              <th className="px-2.5 py-1.5 font-medium">标的 / 入选价</th>
              <th className="px-2.5 py-1.5 text-right font-medium">次日开盘</th>
              <th className="px-2.5 py-1.5 text-right font-medium">次日冲高</th>
              <th className="px-2.5 py-1.5 text-right font-medium">次日收盘</th>
              <th className="px-2.5 py-1.5 text-right font-medium">3日收盘</th>
              <th className="px-2.5 py-1.5 text-right font-medium">5日收盘</th>
              <th className="px-2.5 py-1.5 font-medium">入选简评</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-hairline">
            {history.length === 0 ? (
              <tr>
                <td colSpan={9} className="py-8 text-center text-ink2">
                  当前筛选条件下暂无选股历史记录。
                </td>
              </tr>
            ) : (
              history.map((it) => {
                const histQueue = {
                  title: "选股历史验真队列",
                  items: history.map((x) => ({
                    symbol: x.symbol,
                    name: x.name,
                    tag: `${x.trade_date.slice(5)} ${x.strategy_name}`,
                  })),
                };
                return (
                  <tr
                    key={`${it.trade_date}-${it.strategy_id}-${it.symbol}`}
                    onContextMenu={(e) => {
                      e.preventDefault();
                      onContextMenu({ x: e.clientX, y: e.clientY, symbol: it.symbol, name: it.name });
                    }}
                    className="hover:bg-subtle/60"
                  >
                    <td className="font-mono-num whitespace-nowrap px-2.5 py-1.5">
                      <span className="text-ink1">{it.trade_date.slice(5)}</span>
                      <span className="ml-1 rounded bg-subtle px-1 py-0.5 text-[9.5px] text-ink2">
                        {it.emotion_label}
                      </span>
                    </td>
                    <td className="whitespace-nowrap px-2.5 py-1.5">
                      <span className="font-semibold text-ink1">{it.strategy_name}</span>
                      <span className="ml-1 rounded bg-gold/15 px-1 text-[9.5px] font-bold text-gold">
                        {it.grade}
                      </span>
                    </td>
                    <td className="whitespace-nowrap px-2.5 py-1.5">
                      <button
                        type="button"
                        onClick={() => onSelectStock(it.symbol, true, histQueue)}
                        className="font-bold text-ink1 hover:text-optic"
                      >
                        {it.name}
                      </button>
                      <span className="font-mono-num ml-1 text-[10px] text-ink2">
                        {fmtPrice(it.entry_close)}
                      </span>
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
                    <td className="max-w-[220px] truncate px-2.5 py-1.5 text-[10.5px] text-ink2" title={it.reason_brief}>
                      {it.reason_brief}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}

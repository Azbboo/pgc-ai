"use client";

import { Layers, Trophy, X } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { StrategyLeaderboardRow } from "@/types/terminal";
import {
  filterAndSortLeaderboard,
  pctTone,
  safeNum,
  type EvolutionGroupFilter,
  type EvolutionSortKey,
} from "./strategyEvolutionUtils";

interface StrategyEvolutionSidebarProps {
  leaderboard: StrategyLeaderboardRow[];
  focusedStrategy: string;
  groupFilter: EvolutionGroupFilter;
  sortBy: EvolutionSortKey;
  categoryMap: Map<string, string>;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  onChangeGroup: (group: EvolutionGroupFilter) => void;
  onChangeSort: (sort: EvolutionSortKey) => void;
  onSelectStrategy: (strategyId: string) => void;
}

const GROUP_TABS: Array<{ id: EvolutionGroupFilter; label: string }> = [
  { id: "all", label: "全部" },
  { id: "auction", label: "竞价" },
  { id: "intraday", label: "短线" },
  { id: "trend", label: "趋势" },
];

const SORT_TABS: Array<{ id: EvolutionSortKey; label: string }> = [
  { id: "return", label: "按收益" },
  { id: "win_rate", label: "按胜率" },
  { id: "low_noodle", label: "低大面" },
];

export function StrategyEvolutionSidebar({
  leaderboard,
  focusedStrategy,
  groupFilter,
  sortBy,
  categoryMap,
  mobileOpen,
  onCloseMobile,
  onChangeGroup,
  onChangeSort,
  onSelectStrategy,
}: StrategyEvolutionSidebarProps) {
  const activeCount = leaderboard.filter((r) => r.status === "ACTIVE").length;
  const shadowCount = leaderboard.filter((r) => r.status === "SHADOW").length;
  const sortedRows = filterAndSortLeaderboard(leaderboard, {
    group: groupFilter,
    sortBy,
    categoryMap,
  });
  const topLeader = sortedRows[0] ?? null;

  const content = (
    <aside className="flex h-full w-[268px] shrink-0 flex-col rounded-[var(--desk-round)] border border-hairline bg-panel text-xs">
      <div className="flex items-center justify-between border-b border-hairline px-3 py-2.5">
        <div className="flex items-center gap-1.5">
          <Trophy className="h-3.5 w-3.5 text-gold" />
          <span className="font-bold text-ink1">策略战绩榜</span>
          <span className="font-mono-num tabular-nums rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
            {activeCount || leaderboard.length}套
          </span>
        </div>
        <button
          type="button"
          onClick={onCloseMobile}
          aria-label="收起策略榜"
          className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1 lg:hidden"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      <div className="space-y-1.5 border-b border-hairline px-2.5 py-2">
        <div className="grid grid-cols-4 gap-1 rounded-md bg-subtle p-0.5 text-[10.5px]">
          {GROUP_TABS.map((g) => (
            <button
              key={g.id}
              type="button"
              onClick={() => onChangeGroup(g.id)}
              className={`rounded py-1 font-medium transition-colors ${
                groupFilter === g.id
                  ? "bg-panel font-semibold text-ink1 shadow-sm"
                  : "text-ink2 hover:text-ink1"
              }`}
            >
              {g.label}
            </button>
          ))}
        </div>

        <div className="flex items-center justify-between text-[10px] text-ink2">
          <span>排序口径</span>
          <div className="flex items-center gap-1">
            {SORT_TABS.map((s) => (
              <button
                key={s.id}
                type="button"
                onClick={() => onChangeSort(s.id)}
                className={`rounded px-1.5 py-0.5 transition-colors ${
                  sortBy === s.id
                    ? "bg-optic/15 font-semibold text-optic"
                    : "hover:bg-subtle hover:text-ink1"
                }`}
              >
                {s.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="flex-1 space-y-1 overflow-y-auto p-2">
        <button
          type="button"
          onClick={() => {
            onSelectStrategy("ALL");
            onCloseMobile();
          }}
          className={`flex w-full items-center justify-between gap-2 rounded-md border px-2.5 py-2 text-left transition-colors ${
            focusedStrategy === "ALL"
              ? "border-optic/70 bg-optic/10"
              : "border-hairline/80 bg-panel/70 hover:border-optic/40"
          }`}
        >
          <div className="min-w-0">
            <div className="flex items-center gap-1.5">
              <Layers className="h-3.5 w-3.5 shrink-0 text-optic" />
              <span className="truncate font-bold text-ink1">全部策略总览</span>
            </div>
            <div className="mt-0.5 text-[10px] text-ink2">
              {shadowCount > 0 ? `Top3 领跑 + ${shadowCount} 影子跟测` : "Top3 领跑曲线横向对比"}
            </div>
          </div>
          {topLeader && (
            <div className="font-mono-num tabular-nums shrink-0 text-right">
              <div className={`text-[11px] font-bold ${pctTone(topLeader.portfolio_return_pct)}`}>
                {fmtPct(topLeader.portfolio_return_pct)}
              </div>
              <div className="text-[9.5px] text-ink2">领跑</div>
            </div>
          )}
        </button>

        <div className="px-1 pt-1.5 text-[10px] font-medium text-ink2">
          单策略精看（{sortedRows.length}）
        </div>

        {sortedRows.length === 0 ? (
          <div className="rounded border border-dashed border-hairline px-3 py-6 text-center text-[11px] text-ink2">
            当前分组暂无已验真策略。
          </div>
        ) : (
          sortedRows.map((row, idx) => {
            const active = focusedStrategy === row.strategy_id && row.status !== "SHADOW";
            const rankCls =
              idx === 0
                ? "bg-up/15 text-up"
                : idx === 1
                  ? "bg-gold/15 text-gold"
                  : idx === 2
                    ? "bg-optic/15 text-optic"
                    : "bg-subtle text-ink2";
            return (
              <button
                key={row.version_id}
                type="button"
                onClick={() => {
                  onSelectStrategy(row.strategy_id);
                  onCloseMobile();
                }}
                className={`flex w-full items-center justify-between gap-2 rounded-md border px-2 py-1.5 text-left transition-colors ${
                  active
                    ? "border-optic/70 bg-optic/10"
                    : "border-transparent bg-panel/60 hover:border-hairline hover:bg-panel"
                }`}
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5">
                    <span
                      className={`font-mono-num tabular-nums flex h-4 w-4 shrink-0 items-center justify-center rounded text-[9.5px] font-bold ${rankCls}`}
                    >
                      {idx + 1}
                    </span>
                    <span className="truncate text-[11.5px] font-semibold text-ink1">
                      {row.short_name || row.strategy_name}
                    </span>
                    <span className="font-mono-num tabular-nums shrink-0 text-[9.5px] text-ink2">
                      {row.version_tag}
                    </span>
                    {row.status === "SHADOW" && (
                      <span className="shrink-0 rounded bg-purpleWarn/15 px-1 py-0.5 text-[9px] font-semibold text-purpleWarn">
                        影子
                      </span>
                    )}
                  </div>
                  <div className="font-mono-num tabular-nums mt-0.5 flex items-center gap-2 pl-5 text-[10px] text-ink2">
                    <span>胜 {safeNum(row.win_rate).toFixed(0)}%</span>
                    <span>
                      均{" "}
                      <b className={pctTone(row.avg_close_pct)}>
                        {fmtPct(safeNum(row.avg_close_pct))}
                      </b>
                    </span>
                    <span>面 {safeNum(row.big_noodle_rate).toFixed(0)}%</span>
                  </div>
                </div>

                <div className="font-mono-num tabular-nums shrink-0 text-right">
                  <div className={`text-[11.5px] font-bold ${pctTone(row.portfolio_return_pct)}`}>
                    {fmtPct(safeNum(row.portfolio_return_pct))}
                  </div>
                  <div className="text-[9.5px] text-ink2">
                    撤{safeNum(row.portfolio_max_dd_pct).toFixed(1)}%
                  </div>
                </div>
              </button>
            );
          })
        )}
      </div>
    </aside>
  );

  return (
    <>
      <div className="hidden h-full lg:flex">{content}</div>
      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div className="h-full shadow-2xl">{content}</div>
          <button
            type="button"
            aria-label="关闭策略榜遮罩"
            onClick={onCloseMobile}
            className="flex-1 bg-black/50 backdrop-blur-[1px]"
          />
        </div>
      )}
    </>
  );
}

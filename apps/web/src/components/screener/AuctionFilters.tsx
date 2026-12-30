import { X } from "lucide-react";
import type { AuctionScorerVersion, AuctionStrategyFilter } from "@/types/callAuction";
import type { PlanGroup } from "./auctionPlan";
import { HISTORICAL_LEGACY_LABEL, V6_STRATEGY_PILLS } from "./auctionPresentation";
import type { AuctionSortKey } from "./auctionTableHelpers";

type Props = {
  sortKey: AuctionSortKey;
  toggleSort: (key: AuctionSortKey) => void;
  group: PlanGroup;
  setGroup: (group: PlanGroup) => void;
  partition: { included: number; outside: number } | null;
  total: number;
  scorerVersion?: AuctionScorerVersion;
  strategyCounts: Record<string, number>;
  strategyFilter: AuctionStrategyFilter;
  onChangeStrategyFilter: (f: AuctionStrategyFilter) => void;
  selectedSectorName: string | null;
  onClearSector: () => void;
};

export function AuctionFilters({
  sortKey,
  toggleSort,
  partition,
  group,
  setGroup,
  scorerVersion = "v6",
  strategyCounts,
  strategyFilter,
  onChangeStrategyFilter,
  selectedSectorName,
  onClearSector,
  total,
}: Props) {
  return (
    <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 px-3 py-2">
      <div className="flex min-w-0 flex-wrap items-center gap-1.5">
        {partition && (
          <div
            role="group"
            aria-label="按计划筛选"
            title="按该日 09:15 前最后确认的跟踪计划区分。当前待买预案单独标记"
            className="flex gap-1 rounded-lg bg-subtle p-0.5 text-[11px] max-lg:w-full max-lg:[&>button]:h-8 max-lg:[&>button]:flex-1"
          >
            {(
              [
                ["both", "全部"],
                ["included", "计划内 " + partition.included],
                ["outside", "计划外 " + partition.outside],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                onClick={() => setGroup(id)}
                aria-pressed={id === group}
                className="font-mono-num tabular-nums rounded px-2 py-1 text-ink2 aria-pressed:bg-panel aria-pressed:text-optic"
              >
                {label}
              </button>
            ))}
          </div>
        )}
        {scorerVersion === "v6" ? (
          <div className="flex min-w-0 flex-wrap gap-1 max-lg:w-full max-lg:flex-nowrap max-lg:overflow-auto">
            {V6_STRATEGY_PILLS.map((pill) => {
              const active = strategyFilter === pill.key;
              const cnt =
                pill.key === "all"
                  ? (strategyCounts.all ?? strategyCounts.v6_steady ?? 0)
                  : (strategyCounts[pill.key] ?? 0);
              return (
                <button
                  key={pill.key}
                  type="button"
                  onClick={() => onChangeStrategyFilter(pill.key)}
                  aria-pressed={active}
                  className={`flex shrink-0 items-center gap-1 rounded-lg px-2 py-1 max-lg:h-8 text-[11px] transition-colors ${
                    active
                      ? "border-optic/60 bg-optic/15 font-bold text-optic"
                      : "border-hairline bg-subtle/50 text-ink2 hover:text-ink1"
                  }`}
                >
                  <span>{pill.label}</span>
                  <span className="font-mono-num tabular-nums rounded bg-panel px-1 text-[10px] text-ink1">{cnt}</span>
                </button>
              );
            })}
          </div>
        ) : (
          <div className="flex min-w-0 flex-wrap items-center gap-1.5">
            <span className="rounded-md border border-purpleWarn/40 bg-purpleWarn/10 px-2 py-1 text-[11px] font-medium text-purpleWarn">
              {HISTORICAL_LEGACY_LABEL}
            </span>
            {strategyFilter === "r08_weak_to_strong" && (
              <button
                type="button"
                onClick={() => onChangeStrategyFilter("all")}
                title="点击清除历史弱转强筛选"
                className="flex items-center gap-1 rounded-md border border-optic/50 bg-optic/10 px-2 py-1 text-[11px] font-semibold text-optic hover:border-optic"
              >
                <span>历史弱转强筛选</span>
                <X className="h-3 w-3" />
              </button>
            )}
          </div>
        )}
        {selectedSectorName && (
          <button
            type="button"
            onClick={onClearSector}
            title="点击清除板块筛选"
            className="flex items-center gap-1 rounded-md border border-gold/45 bg-gold/10 px-2 py-1 text-[11px] font-semibold text-gold hover:border-gold"
          >
            <span>{selectedSectorName} · 清除筛选</span>
            <X className="h-3 w-3" />
          </button>
        )}
      </div>
      <div className="ml-auto flex shrink-0 items-center gap-2 text-[11px] text-ink2">
        <span className="font-mono-num tabular-nums hidden xl:inline">
          共 <b className="text-ink1">{total}</b> 只 · 展开查看竞价轨迹
        </span>
        <div role="group" aria-label="快捷排序" className="flex rounded-md bg-subtle p-0.5">
          {([["score", "综合分"], ["after_auc_pct", "相对竞价强弱"]] as const).map(([key, label]) => (
            <button
              type="button"
              key={key}
              aria-pressed={sortKey === key}
              className="whitespace-nowrap rounded px-2 py-1 hover:text-ink1 aria-pressed:bg-panel aria-pressed:text-optic"
              onClick={() => toggleSort(key)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

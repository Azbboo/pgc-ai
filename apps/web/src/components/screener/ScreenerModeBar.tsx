"use client";

import {
  Activity,
  Clock,
  LayoutGrid,
  PanelRightClose,
  PanelRightOpen,
  RefreshCw,
  Table2,
} from "lucide-react";
import type { StrategyArenaPayload } from "@/types/terminal";

export type ScreenerWorkspaceMode = "auction" | "radar" | "evolution";
export type RadarDisplayMode = "split" | "chart" | "table" | "timeline";

export function effectiveDisplayMode(display: RadarDisplayMode, historical: boolean, narrow: boolean) {
  return (historical && display === "chart") || ((historical || narrow) && display === "split") ? "table" : display;
}

type Props = {
  mode: ScreenerWorkspaceMode;
  historical: boolean;
  dayControl: React.ReactNode;
  displayMode: RadarDisplayMode;
  arena: StrategyArenaPayload | null;
  loading: boolean;
  refreshing: boolean;
  poolCollapsed: boolean;
  poolCount: number;
  setDisplayMode: (mode: RadarDisplayMode) => void;
  onTogglePool: () => void;
  onRefresh: () => void;
};

export function ScreenerModeBar({
  mode,
  displayMode,
  arena,
  dayControl,
  historical,
  loading,
  refreshing,
  poolCollapsed,
  poolCount,
  setDisplayMode,
  onTogglePool,
  onRefresh,
}: Props) {
  const triggered = arena?.intraday_timeline_meta?.total_triggered ?? 0;
  if (mode !== "radar") return null;

  return (
    <div className="pgc-screen-modes pgc-workspace-bar justify-between text-xs">
      {dayControl}
      <div className={"flex flex-wrap items-center gap-1 whitespace-nowrap text-xs" + (!historical ? " max-sm:contents" : "")}>
        <div
          role="group"
          aria-label="选股视图"
          className={"flex items-center gap-0.5 rounded-subtle border border-hairline bg-rail p-0.5 text-xs" +
            (!historical ? " max-sm:order-last max-sm:w-full max-sm:[&>button]:flex-1 max-sm:[&>button]:justify-center" : "")}
        >
          {(
            [
              ["split", "图+表", LayoutGrid],
              ["chart", "象限图", Activity],
              ["table", "明细表", Table2],
              ["timeline", "时间轴", Clock],
            ] as const
          ).filter(([id]) => !historical || id === "table" || id === "timeline").map(([id, label, Icon]) => (
            <button
              key={id}
              type="button"
              onClick={() => setDisplayMode(id)}
              aria-pressed={displayMode === id}
              className={
                (id === "split" ? "hidden sm:flex" : "flex") +
                " h-6 items-center gap-1 rounded-subtle px-2 text-ink2 max-sm:px-1.5 transition-colors hover:text-ink1 aria-pressed:bg-panel aria-pressed:text-optic"
              }
            >
              <Icon size={13} className="max-sm:hidden" />
              {label}
              {id === "timeline" && Number.isFinite(triggered) && triggered > 0 && (
                <span className="font-mono-num tabular-nums rounded-subtle bg-subtle px-1 text-[10px]">{triggered}</span>
              )}
            </button>
          ))}
        </div>

        <button
          type="button"
          disabled={loading || refreshing}
          onClick={onRefresh}
          aria-label="刷新"
          title="刷新"
          className="flex size-8 shrink-0 items-center justify-center rounded-subtle text-ink2 hover:bg-subtle hover:text-optic max-sm:ml-auto"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading || refreshing ? "animate-spin" : ""}`} />
        </button>
        {!historical && <PoolToggle poolCollapsed={poolCollapsed} poolCount={poolCount} onTogglePool={onTogglePool} />}
      </div>
    </div>
  );
}

export function PoolToggle({
  poolCollapsed,
  poolCount,
  onTogglePool,
}: Pick<Props, "poolCollapsed" | "poolCount" | "onTogglePool">) {
  const Icon = poolCollapsed ? PanelRightOpen : PanelRightClose;
  return (
    <button
      type="button"
      onClick={onTogglePool}
      aria-expanded={!poolCollapsed}
      className="flex h-7 items-center gap-1 whitespace-nowrap rounded-subtle border border-hairline bg-rail px-2 text-xs text-ink2 hover:text-ink1 aria-expanded:text-optic max-sm:px-1"
    >
      <Icon size={14} className="max-sm:hidden" />
      待买预案 <span className="font-mono-num tabular-nums">({poolCount})</span>
    </button>
  );
}

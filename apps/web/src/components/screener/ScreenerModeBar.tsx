"use client";

import {
  Activity,
  LayoutGrid,
  PanelRightClose,
  PanelRightOpen,
  RefreshCw,
  Sunrise,
  Table2,
  Target,
  Trophy,
} from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { UnderlineTabs } from "@/components/shared/UnderlineTabs";
import type { StrategyArenaPayload } from "@/types/terminal";

export type ScreenerWorkspaceMode = "auction" | "radar" | "evolution";
export type RadarDisplayMode = "split" | "chart" | "table";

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
  handleModeChange: (mode: ScreenerWorkspaceMode) => void;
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
  handleModeChange,
  setDisplayMode,
  onTogglePool,
  onRefresh,
}: Props) {
  const strategyCountLabel = arena?.strategies.length;
  const navMode = useTerminalStore((s) => s.navMode);
  const flight = navMode === "flight";
  if (flight && mode !== "radar") return null;

  const tools = (
    <div className="flex flex-wrap items-center gap-1 whitespace-nowrap text-xs">
      {!flight && dayControl}
      {!historical && mode === "radar" && (
        <div
          role="group"
          aria-label="选股视图"
          className="flex items-center gap-0.5 rounded-[5px] border border-hairline bg-rail p-0.5 text-xs"
        >
          {(
            [
              ["split", "图+表", LayoutGrid],
              ["chart", "象限图", Activity],
              ["table", "明细表", Table2],
            ] as const
          ).map(([id, label, Icon]) => (
            <button
              key={id}
              type="button"
              onClick={() => setDisplayMode(id)}
              aria-pressed={displayMode === id}
              className={
                (id === "split" ? "hidden sm:flex" : "flex") +
                " h-6 items-center gap-1 rounded-[3px] px-2 text-ink2 max-sm:px-1.5 transition-colors hover:text-ink1 aria-pressed:bg-panel aria-pressed:text-optic"
              }
            >
              <Icon size={13} className="max-sm:hidden" />
              {label}
            </button>
          ))}
        </div>
      )}

      {mode === "radar" && (
        <button
          type="button"
          disabled={loading || refreshing}
          onClick={onRefresh}
          aria-label="刷新"
          title="刷新"
          className="flex size-8 shrink-0 items-center justify-center rounded-[5px] text-ink2 hover:bg-subtle hover:text-optic"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading || refreshing ? "animate-spin" : ""}`} />
        </button>
      )}
      {!historical && <PoolToggle poolCollapsed={poolCollapsed} poolCount={poolCount} onTogglePool={onTogglePool} />}
    </div>
  );
  if (flight) {
    return (
      <div className="pgc-screen-modes flex h-[34px] shrink-0 items-center justify-between gap-1 bg-panel px-2 max-sm:px-1">
        {dayControl}
        {tools}
      </div>
    );
  }
  return (
    <UnderlineTabs
      size="sm"
      className="pgc-screen-modes bg-panel"
      ariaLabel="选股工作台模式"
      activeKey={mode}
      onChange={handleModeChange}
      items={[
        {
          key: "auction",
          label: "竞价选股",
          title: "09:25 竞价选股",
          icon: <Sunrise className="h-3.5 w-3.5 text-gold" />,
          tone: "gold",
        },
        {
          key: "radar",
          label: "选股雷达",
          badge: strategyCountLabel,
          icon: <Target className="h-3.5 w-3.5 text-optic" />,
          tone: "optic",
        },
        {
          key: "evolution",
          label: "策略进化",
          title: "战绩验真与策略进化",
          icon: <Trophy className="h-3.5 w-3.5 text-gold" />,
          badge: (arena?.pending_proposals ?? 0) > 0 ? arena!.pending_proposals : null,
          tone: "gold",
        },
      ]}
      rightSlot={tools}
    />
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
      className="flex h-7 items-center gap-1 whitespace-nowrap rounded-[5px] border border-hairline bg-rail px-2 text-xs text-ink2 hover:text-ink1 aria-expanded:text-optic max-sm:px-1"
    >
      <Icon size={14} className="max-sm:hidden" />
      待买预案 <span className="font-mono-num tabular-nums">({poolCount})</span>
    </button>
  );
}

"use client";

import { useState } from "react";
import Link from "next/link";
import { ArrowUpRight, ClipboardList, FolderPlus, RefreshCw } from "lucide-react";
import { usePlans } from "@/components/trade/usePlans";
import { activePoolItem } from "@/lib/researchPoolLevels";
import { safeNum } from "@/lib/formatters";
import { poolGrade } from "@/lib/poolLabels";
import { useTerminalStore, type QuickViewQueueContext } from "@/stores/useTerminalStore";
import type { ResearchPoolItem } from "@/types/terminal";
import { PendingPoolItem } from "./PendingPoolItem";
import { PlanPoolCard, type PoolActions } from "./PlanPoolCard";

interface ResearchPoolSidebarProps extends PoolActions {
  researchPool: ResearchPoolItem[];
  positionCapPct: number | null;
  auditingPool: boolean;
  reanalyzing: boolean;
  onAuditPool: () => void;
  onReanalyze: () => void;
  onInspectStock: (item: ResearchPoolItem, queue: QuickViewQueueContext) => void;
}

export function ResearchPoolSidebar({
  researchPool,
  positionCapPct,
  auditingPool,
  reanalyzing,
  onAuditPool,
  onReanalyze,
  onInspectStock,
  ...actions
}: ResearchPoolSidebarProps) {
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const [showArchivedStages, setShowArchivedStages] = useState(false);
  const archivedCount = researchPool.filter((x) => x.lifecycle_stage === "ELIMINATED" || x.lifecycle_stage === "EXITED").length;
  const visiblePool = showArchivedStages
    ? researchPool
    : researchPool.filter((x) => x.lifecycle_stage !== "ELIMINATED" && x.lifecycle_stage !== "EXITED");
  const active = visiblePool.filter(activePoolItem);
  const entries = usePlans(false, active.length > 0, true);
  const sCount = active.filter((x) => x.ai_grade === "S").length;
  const aCount = active.filter((x) => x.ai_grade === "A").length;
  const pendingAiCount = visiblePool.filter((x) => x.plan_status === "AI_PENDING").length;
  const totalPlannedPct = active.reduce((acc, x) => acc + safeNum(x.planned_pct), 0);
  const queue: QuickViewQueueContext = {
    title: "待买预案",
    items: visiblePool.map((item) => ({ symbol: item.symbol, name: item.name, tag: poolGrade(item) })),
  };

  if (hidden)
    return (
      <aside
        id="screen-pool"
        className="pgc-surface flex w-full min-w-0 scroll-mt-11 shrink-0 items-center justify-center border-hairline bg-rail p-6 text-xs text-ink2 lg:w-[365px] xl:w-[392px]"
      >
        隐私模式已隐藏待买预案
      </aside>
    );

  return (
    <aside
      id="screen-pool"
      className="pgc-surface flex w-full min-w-0 scroll-mt-11 shrink-0 flex-col border-hairline bg-rail lg:w-[365px] xl:w-[392px]"
    >
      <div className="flex flex-wrap items-center justify-between gap-1 border-b border-hairline bg-panel px-2.5 py-2">
        <div>
          <div className="flex items-center gap-1.5 text-xs font-bold text-ink1">
            <ClipboardList className="h-3.5 w-3.5 text-optic" />
            <span>待买预案</span>
            <Link
              href="/trade?tab=plan"
              className="ml-1 inline-flex items-center gap-0.5 text-[11px] font-medium text-optic hover:underline"
            >
              打开完整预案作战台
              <ArrowUpRight size={11} />
            </Link>
          </div>
          <div className="font-mono-num tabular-nums mt-0.5 flex flex-wrap items-center gap-2 text-[10px] text-ink2">
            <span>活跃 {active.length} 只</span>
            <span className="text-up">重点 {sCount}</span>
            <span className="text-optic">关注 {aCount}</span>
            {pendingAiCount > 0 && <span className="text-gold">待核对 {pendingAiCount}</span>}
            <span className={positionCapPct != null && totalPlannedPct > positionCapPct ? "font-bold text-gold" : ""}>
              计划总仓 {totalPlannedPct}%
            </span>
            {archivedCount > 0 && (
              <button
                type="button"
                onClick={() => setShowArchivedStages((v) => !v)}
                className="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2 hover:text-ink1"
              >
                {showArchivedStages ? `隐藏了结/淘汰(${archivedCount})` : `看已了结/淘汰(${archivedCount})`}
              </button>
            )}
          </div>
        </div>
        <div className="ml-auto flex shrink-0 items-center gap-1">
          <button
            type="button"
            disabled={auditingPool || active.length === 0}
            onClick={onAuditPool}
            title="按最新收盘价核对次日表现"
            className="rounded border border-gold/45 bg-gold/10 px-2 py-1 text-[11px] font-semibold text-gold hover:bg-gold hover:text-[var(--gold-ink)] disabled:opacity-40"
          >
            {auditingPool ? "验真中" : "次日验真"}
          </button>
          <button
            type="button"
            disabled={reanalyzing || active.length === 0}
            onClick={onReanalyze}
            className="flex items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 hover:border-optic/60 disabled:opacity-40"
          >
            <RefreshCw className={`h-3 w-3 ${reanalyzing ? "animate-spin" : ""}`} />
            重评
          </button>
        </div>
      </div>

      <div className="min-h-0 flex-1 space-y-1.5 overflow-y-auto p-1.5">
        {visiblePool.length === 0 ? (
          <div className="rounded-md border border-dashed border-hairline bg-panel/60 px-4 py-10 text-center text-xs text-ink2">
            <FolderPlus className="mx-auto mb-2 h-6 w-6 text-optic/70" />
            <div className="font-semibold text-ink1">{researchPool.length > 0 ? "暂无跟踪中的预案" : "暂无待买预案"}</div>
            <p className="mt-1 text-[11px] leading-relaxed">在选股结果中点「+预案」加入。</p>
          </div>
        ) : (
          visiblePool.map((item) => {
            const inspect = () => onInspectStock(item, queue);
            return item.plan_status === "AI_PENDING" ? (
              <PendingPoolItem key={item.agent_pick_id || item.pool_id} item={item} inspect={inspect} />
            ) : (
              <PlanPoolCard key={item.pool_id} item={item} inspect={inspect} entries={entries} {...actions} />
            );
          })
        )}
      </div>
    </aside>
  );
}

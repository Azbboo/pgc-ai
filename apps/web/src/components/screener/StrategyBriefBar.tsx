"use client";

import dynamic from "next/dynamic";
import { useState } from "react";
import { FlaskConical, BookOpen, ChevronDown, PanelLeftOpen, ShieldAlert, Sparkles } from "lucide-react";
import type {
  StrategyArenaPayload,
  StrategyArenaSelectionId,
  StrategyArenaSummaryItem,
} from "@/types/terminal";
import { StrategyReport } from "./StrategyReport";
import { suitabilityPillClass } from "./strategyNavUtils";

const StrategyLab = dynamic(() => import("./StrategyLab"), { ssr: false });

interface StrategyBriefBarProps {
  arena: StrategyArenaPayload;
  selectionId: StrategyArenaSelectionId;
  activeSummary: StrategyArenaSummaryItem | null;
  ranking: React.ReactNode;
  selectedCount: number;
  analyzing: boolean;
  navCollapsed: boolean;
  onExpandNav: () => void;
  onOpenMobileNav: () => void;
  onOpenPlaybook: () => void;
  onGoEvolution: () => void;
  onBatchAdd: () => void;
  onStudy: () => void;
}

export function StrategyBriefBar({
  arena,
  selectionId,
  ranking,
  activeSummary,
  selectedCount,
  analyzing,
  navCollapsed,
  onExpandNav,
  onOpenMobileNav,
  onOpenPlaybook,
  onGoEvolution,
  onStudy,
  onBatchAdd,
}: StrategyBriefBarProps) {
  const [lab, setLab] = useState<boolean | null>(null);
  const [more, setMore] = useState(false);
  const isResonance = selectionId === "resonance";
  const selectedMeta = arena.selected_strategy;

  return (
    <div className="shrink-0 border-b border-hairline bg-rail/35 px-2 text-xs text-ink2">
      <div className="flex min-h-8 flex-wrap items-center gap-1">
        <button
          type="button"
          id="screener-nav-button"
          aria-haspopup="dialog"
          onClick={onOpenMobileNav}
          className="inline-flex h-8 items-center gap-1 rounded px-1 hover:text-optic lg:hidden"
        >
          <PanelLeftOpen size={14} />
          策略目录
        </button>
        {navCollapsed && (
          <button
            type="button"
            onClick={onExpandNav}
            className="hidden h-7 items-center gap-1 rounded px-2 hover:bg-subtle hover:text-optic lg:inline-flex"
          >
            <PanelLeftOpen size={14} />
            展开策略目录
          </button>
        )}
        <button type="button" onClick={onOpenPlaybook} className="desk-button">
          <BookOpen size={14} />
          战法详解
        </button>
        {ranking}
        <button
          type="button"
          className="ml-auto inline-flex min-h-8 items-center rounded-[5px] px-1.5 hover:bg-subtle md:hidden"
          aria-controls="screener-extra-commands"
          aria-expanded={more}
          onClick={() => setMore(!more)}
        >
          {more ? "收起" : "更多"}
          <ChevronDown size={14} className={more ? "rotate-180" : ""} />
        </button>
        <div
          id="screener-extra-commands"
          className={(more ? "flex" : "hidden") + " flex-wrap items-center gap-1 max-md:basis-full md:flex"}
        >
          <button type="button" className="desk-button" onClick={() => setLab(true)}>
            <FlaskConical size={14} />
            条件实验室
          </button>
          {lab !== null && <StrategyLab open={lab} close={() => setLab(false)} />}
          <StrategyReport strategies={arena.strategies} active={selectionId} onEvolution={onGoEvolution} />
          <span className="font-mono-num tabular-nums ml-1 text-[11px] text-ink2">
            {arena.live_status?.is_live ? "盘中" : "收盘快照"} · {arena.total_scanned.toLocaleString("zh-CN")}{" "}
            只
          </span>
        </div>
        {selectedCount > 0 && (
          <div className="ml-auto flex flex-wrap items-center gap-2">
            <button className="desk-button !text-optic" disabled={selectedCount > 12} onClick={onStudy}>
              {selectedCount > 12 ? "最多研究 12 只" : "研究所选 " + selectedCount + " 只"}
            </button>
            <button
              type="button"
              disabled={analyzing}
              onClick={onBatchAdd}
              className="inline-flex min-h-8 items-center gap-1 rounded-[5px] bg-optic/15 px-2 font-semibold text-optic hover:bg-optic/20 disabled:opacity-50"
            >
              <Sparkles size={14} />
              {analyzing ? "规则分级中…" : "加入待买预案 (" + selectedCount + ")"}
            </button>
          </div>
        )}
        {selectionId !== "opportunities" && (
          <div className="flex min-w-0 flex-1 items-center gap-1.5 whitespace-nowrap max-md:basis-full max-md:whitespace-normal md:min-w-40">
            {!isResonance && activeSummary && (
              <>
                <span className="font-mono-num tabular-nums shrink-0 rounded bg-subtle px-1.5 py-0.5 text-[11px] text-ink2">
                  {activeSummary.version_tag}
                </span>
                <span
                  className={`shrink-0 rounded px-1.5 py-0.5 text-[11px] font-medium ${suitabilityPillClass(
                    activeSummary.suit_tone
                  )}`}
                >
                  {activeSummary.suitability}
                </span>
              </>
            )}

            {isResonance && (
              <span className="rounded-lg bg-gold/12 px-1.5 py-0.5 text-[11px] font-bold text-gold">
                主战合流 · {arena.resonance_summary?.eligible_strategy_count ?? 0} 套参与
              </span>
            )}

            <span
              className="min-w-0 flex-1 text-[11px] leading-relaxed max-md:line-clamp-2 md:truncate"
              title={selectedMeta.tagline}
            >
              {selectedMeta.tagline}
            </span>
          </div>
        )}
      </div>

      {!isResonance && activeSummary?.is_observation_demoted && (
        <div className="flex items-center gap-1.5 rounded-lg bg-gold/10 px-2.5 py-1 text-[11px] text-gold">
          <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
          <span>{activeSummary.observation_warning || "近期跟踪样本不足或表现偏弱，仅保留观察。"}</span>
        </div>
      )}

      {arena.emotion.stage_blocked && (
        <div className="flex items-center gap-1.5 rounded-lg bg-down/10 px-2.5 py-1 text-[11px] text-down">
          <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
          <span>
            {isResonance
              ? `${arena.emotion.stage_label}阶段，主战策略暂停，暂无共振信号。`
              : `${arena.emotion.protection || "触发策略保护"}，下方候选仅供复盘。`}
          </span>
        </div>
      )}
    </div>
  );
}

"use client";

import { InfoTip } from "@/components/shared/InfoTip";

import dynamic from "next/dynamic";
import { useState } from "react";
import { FlaskConical, BookOpen, ChevronDown, PanelLeftOpen, Sparkles } from "lucide-react";
import type {
  StrategyArenaPayload,
  StrategyArenaSelectionId,
  StrategyArenaSummaryItem,
} from "@/types/terminal";
import { BudgetReading } from "./RiskReadings";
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
  const summary = !isResonance && selectionId !== "opportunities" ? activeSummary : null;
  const observe = summary?.is_observation_demoted;
  const paused = arena.emotion.stage_blocked;
  const details = [
    selectedMeta.tagline,
    observe && (summary.observation_warning || "近期样本不足或表现偏弱，仅保留观察。"),
    paused && (isResonance
      ? `${arena.emotion.stage_label}阶段，主战策略暂停，暂无共振信号。`
      : `${arena.emotion.protection || "触发策略保护"}，候选仅供复盘。`),
  ].filter(Boolean).join("\n");

  return (
    <div className="flex min-h-10 shrink-0 flex-wrap items-center gap-2 px-3 text-xs text-ink2">
      <button
        type="button"
        id="screener-nav-button"
        aria-haspopup="dialog"
        onClick={onOpenMobileNav}
        className="inline-flex h-9 items-center gap-1 rounded-subtle bg-subtle px-2 font-medium text-ink1 lg:hidden"
      >
        <PanelLeftOpen size={15} className="text-optic" />
        策略目录
      </button>
      {navCollapsed && (
        <button
          type="button"
          onClick={onExpandNav}
          className="hidden h-8 items-center gap-1 rounded-subtle px-2 font-semibold text-ink1 hover:bg-subtle lg:inline-flex"
        >
          <PanelLeftOpen size={15} className="text-optic" />
          展开策略目录
        </button>
      )}
      <div className="flex min-w-0 max-w-full flex-wrap items-center gap-1">
        <strong className="text-[13px] text-ink1">{selectedMeta.short_name || selectedMeta.name}</strong>
        {summary && (
          <>
            <span className="font-mono-num text-[11px]">{summary.version_tag}</span>
            <span className={`rounded-subtle px-1 py-0.5 text-[11px] ${suitabilityPillClass(summary.suit_tone)}`}>
              {summary.suitability}
            </span>
          </>
        )}
        {isResonance && (
          <span className="font-mono-num text-gold">{arena.resonance_summary?.eligible_strategy_count ?? 0} 套参与</span>
        )}
        <span className="font-mono-num">{arena.items.length} 只</span>
        {(paused || observe) && <b className="text-gold">{paused ? "策略暂停" : "仅观察"}</b>}
        {details && <InfoTip label="策略口径与观察提示" content={details} />}
      </div>
      <BudgetReading selection={selectionId} regime={arena.market_regime} />
      <button type="button" onClick={onOpenPlaybook} className="desk-button">
        <BookOpen size={14} />
        战法详解
      </button>
      {ranking}
      <button
        type="button"
        className="ml-auto inline-flex min-h-8 items-center rounded-subtle px-1.5 hover:bg-subtle md:hidden"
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
          <FlaskConical size={14} className="text-optic" />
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
            className="inline-flex min-h-8 items-center gap-1 rounded-subtle bg-optic/15 px-2 font-semibold text-optic hover:bg-optic/20 disabled:opacity-50"
          >
            <Sparkles size={14} />
            {analyzing ? "规则分级中…" : "加入待买预案 (" + selectedCount + ")"}
          </button>
        </div>
      )}
    </div>
  );
}

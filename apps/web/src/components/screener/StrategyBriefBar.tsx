"use client";

import { BookOpen, PanelLeftOpen, ShieldAlert, Sparkles } from "lucide-react";
import type {
  StrategyArenaPayload,
  StrategyArenaSelectionId,
  StrategyArenaSummaryItem,
} from "@/types/terminal";
import { suitabilityPillClass } from "./strategyNavUtils";

interface StrategyBriefBarProps {
  arena: StrategyArenaPayload;
  selectionId: StrategyArenaSelectionId;
  activeSummary: StrategyArenaSummaryItem | null;
  itemCount: number;
  selectedCount: number;
  analyzing: boolean;
  navCollapsed: boolean;
  onExpandNav: () => void;
  onOpenMobileNav: () => void;
  onOpenPlaybook: () => void;
  onGoEvolution: () => void;
  onBatchAdd: () => void;
}

export function StrategyBriefBar({
  arena,
  selectionId,
  activeSummary,
  itemCount,
  selectedCount,
  analyzing,
  navCollapsed,
  onExpandNav,
  onOpenMobileNav,
  onOpenPlaybook,
  onGoEvolution,
  onBatchAdd,
}: StrategyBriefBarProps) {
  const isResonance = selectionId === "resonance";
  const selectedMeta = arena.selected_strategy;

  return (
    <div className="shrink-0 space-y-1.5 border-b border-hairline bg-rail px-3.5 py-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={onOpenMobileNav}
            className="inline-flex items-center gap-1 rounded border border-hairline bg-panel px-2 py-0.5 text-[11px] font-semibold text-ink1 hover:border-optic lg:hidden"
          >
            <PanelLeftOpen className="h-3.5 w-3.5 text-optic" />
            切换策略
          </button>

          {navCollapsed && (
            <button
              type="button"
              onClick={onExpandNav}
              className="hidden items-center gap-1 rounded border border-hairline bg-panel px-2 py-0.5 text-[11px] font-semibold text-ink1 hover:border-optic lg:inline-flex"
            >
              <PanelLeftOpen className="h-3.5 w-3.5 text-optic" />
              展开策略目录
            </button>
          )}

          <h2 className="text-[13px] font-bold text-ink1">{selectedMeta.name}</h2>

          {!isResonance && activeSummary && (
            <>
              <span className="font-mono-num rounded border border-hairline bg-panel px-1.5 py-0.5 text-[10px] text-ink2">
                {activeSummary.version_tag}
              </span>
              <span
                className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${suitabilityPillClass(
                  activeSummary.suit_tone
                )}`}
              >
                {activeSummary.suitability}
              </span>
            </>
          )}

          {isResonance && (
            <span className="rounded border border-gold/45 bg-gold/12 px-1.5 py-0.5 text-[10px] font-bold text-gold">
              主战合流 · {arena.resonance_summary?.eligible_strategy_count ?? 0} 套参与
            </span>
          )}

          <button
            type="button"
            onClick={onOpenPlaybook}
            className="inline-flex items-center gap-1 rounded border border-optic/45 bg-optic/10 px-2 py-0.5 text-[10.5px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
          >
            <BookOpen className="h-3 w-3" />
            战法详解
          </button>

          {!isResonance && activeSummary && (
            <button
              type="button"
              onClick={onGoEvolution}
              className="font-mono-num hidden items-center gap-2 rounded border border-hairline bg-panel px-2 py-0.5 text-[10.5px] hover:border-optic sm:inline-flex"
            >
              <span>验真 {activeSummary.verified_picks} 笔</span>
              <span>
                给肉 <b className="text-gold">{activeSummary.meat_rate.toFixed(0)}%</b>
              </span>
              <span>
                大面{" "}
                <b className={activeSummary.big_noodle_rate >= 22 ? "text-down" : "text-ink1"}>
                  {activeSummary.big_noodle_rate.toFixed(1)}%
                </b>
              </span>
              <span className="font-sans font-semibold text-optic">战绩进化 ➔</span>
            </button>
          )}
        </div>

        <div className="flex items-center gap-2">
          <span className="font-mono-num text-[11px] text-ink2">
            命中 <b className="text-ink1">{itemCount}</b> 只
          </span>
          <button
            type="button"
            disabled={selectedCount === 0 || analyzing}
            onClick={onBatchAdd}
            className="flex items-center gap-1 rounded bg-optic px-2.5 py-1 text-[11px] font-semibold text-slate-950 hover:opacity-90 disabled:opacity-40"
          >
            <Sparkles className="h-3.5 w-3.5" />
            {analyzing
              ? "规则分级中..."
              : selectedCount > 0
              ? `批量加入明日作战 (${selectedCount})`
              : "勾选加入明日作战"}
          </button>
        </div>
      </div>

      <p className="truncate text-[11px] text-ink2" title={selectedMeta.tagline}>
        {selectedMeta.tagline}
      </p>

      {!isResonance && activeSummary?.is_observation_demoted && (
        <div className="flex items-center gap-1.5 rounded border border-gold/45 bg-gold/10 px-2.5 py-1 text-[11px] text-gold">
          <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
          <span>
            {activeSummary.observation_warning ||
              "该策略近期回测已退居观察位，建议优先关注主线分歧弱转强与早盘竞价战法。"}
          </span>
        </div>
      )}

      {arena.emotion.stage_blocked && (
        <div className="flex items-center gap-1.5 rounded border border-down/45 bg-down/10 px-2.5 py-1 text-[11px] text-down">
          <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
          <span>
            {isResonance
              ? `当前市场处于「${arena.emotion.stage_label}期」，全部主战策略已触发空仓防守保护，暂不输出共振买点。`
              : `当前策略已开启「${arena.emotion.stage_label}期自动空仓保护」：下方候选仅供盘后观察复盘，不建议实盘重仓出手。`}
          </span>
        </div>
      )}
    </div>
  );
}

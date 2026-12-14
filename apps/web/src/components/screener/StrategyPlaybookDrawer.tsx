"use client";

import { useEffect } from "react";
import { AlertTriangle, BookOpen, ShieldCheck, SlidersHorizontal, Target, Trophy, X } from "lucide-react";
import type {
  EmotionStageKey,
  StrategyArenaPayload,
  StrategyArenaSummaryItem,
} from "@/types/terminal";

const STAGE_LABELS: Record<EmotionStageKey, string> = {
  unknown: "待补",
  ice: "冰点",
  start: "启动",
  ferment: "发酵",
  climax: "高潮",
  diverge: "分歧",
  ebb: "退潮",
};

interface StrategyPlaybookDrawerProps {
  open: boolean;
  arena: StrategyArenaPayload;
  activeSummary: StrategyArenaSummaryItem | null;
  onClose: () => void;
  onGoEvolution: () => void;
}

export function StrategyPlaybookDrawer({
  open,
  arena,
  activeSummary,
  onClose,
  onGoEvolution,
}: StrategyPlaybookDrawerProps) {
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const sel = arena.selected_strategy;
  const guide = sel.guide;
  const isResonance = sel.strategy_id === "resonance";

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <button
        type="button"
        aria-label="关闭战法说明书"
        onClick={onClose}
        className="flex-1 bg-black/55 backdrop-blur-[1px]"
      />
      <aside
        role="dialog"
        aria-label={`${sel.name} 战法详解`}
        className="flex h-full w-full max-w-[460px] flex-col border-l border-hairline bg-panel shadow-2xl"
      >
        <div className="flex items-start justify-between gap-3 border-b border-hairline bg-rail px-4 py-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <BookOpen className="h-4 w-4 text-optic" />
              <h3 className="text-sm font-bold text-ink1">{sel.name}</h3>
              {guide?.category_label && (
                <span className="rounded border border-hairline bg-panel px-1.5 py-0.5 text-[10px] text-ink2">
                  {guide.category_label}
                </span>
              )}
              {!isResonance && activeSummary && (
                <span className="font-mono-num tabular-nums rounded border border-optic/40 bg-optic/10 px-1.5 py-0.5 text-[10px] font-semibold text-optic">
                  当前 {activeSummary.version_tag}
                </span>
              )}
            </div>
            <p className="mt-1 text-[11px] leading-relaxed text-ink2">{sel.tagline}</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭"
            className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-4 text-xs">
          <section className="space-y-1.5 rounded-[var(--desk-round)] border border-hairline bg-panel p-3">
            <div className="flex items-center gap-1.5 font-bold text-ink1">
              <Target className="h-3.5 w-3.5 text-optic" />
              核心战法逻辑（赚什么钱）
            </div>
            <p className="leading-relaxed text-ink2">
              {guide?.core_logic || sel.tagline}
            </p>
          </section>

          <section className="space-y-2 rounded-[var(--desk-round)] border border-hairline bg-panel p-3">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 font-bold text-ink1">
                <SlidersHorizontal className="h-3.5 w-3.5 text-gold" />
                当前生效入池硬门槛
              </span>
              {!isResonance && activeSummary && (
                <span className="font-mono-num tabular-nums text-[10px] text-ink2">
                  随 {activeSummary.version_tag} 实时同步
                </span>
              )}
            </div>
            <div className="grid grid-cols-1 gap-1.5">
              {(guide?.thresholds ?? []).map((th) => (
                <div
                  key={`${th.label}-${th.value}`}
                  className="flex items-start justify-between gap-3 rounded border border-hairline/70 bg-panel px-2.5 py-1.5 text-[11px]"
                >
                  <span className="shrink-0 text-ink2">{th.label}</span>
                  <span className="font-mono-num tabular-nums text-right font-semibold text-ink1">{th.value}</span>
                </div>
              ))}
            </div>
          </section>

          <section className="space-y-2 rounded-[var(--desk-round)] border border-hairline bg-panel p-3">
            <div className="flex items-center gap-1.5 font-bold text-ink1">
              <AlertTriangle className="h-3.5 w-3.5 text-gold" />
              适用情绪周期与避坑红线
            </div>
            <div className="flex flex-wrap gap-1.5">
              {sel.best_stages.map((st) => (
                <span
                  key={st}
                  className="rounded border border-up/40 bg-up/10 px-2 py-0.5 text-[10.5px] font-semibold text-up"
                >
                  适用：{STAGE_LABELS[st] ?? st}期
                </span>
              ))}
            </div>
            {guide?.best_stage_note && (
              <p className="text-[11px] leading-relaxed text-ink2">{guide.best_stage_note}</p>
            )}
            <ul className="space-y-1.5 pt-1 text-[11px] text-ink2">
              {(guide?.risk_warnings ?? []).map((warn) => (
                <li key={warn} className="flex items-start gap-1.5 leading-relaxed">
                  <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-down" />
                  <span>{warn}</span>
                </li>
              ))}
            </ul>
          </section>

          <section className="space-y-2 rounded-[var(--desk-round)] border border-hairline bg-panel p-3">
            <div className="flex items-center gap-1.5 font-bold text-ink1">
              <ShieldCheck className="h-3.5 w-3.5 text-up" />
              买卖点与风控纪律
            </div>
            <div className="space-y-1.5 text-[11px] leading-relaxed text-ink2">
              <div>
                <b className="text-ink1">买点节奏：</b>
                {guide?.entry_discipline}
              </div>
              <div>
                <b className="text-ink1">止盈止损：</b>
                {guide?.exit_discipline}
              </div>
            </div>
          </section>
        </div>

        <div className="flex items-center justify-between gap-2 border-t border-hairline bg-rail px-4 py-2.5">
          {!isResonance ? (
            <button
              type="button"
              onClick={() => {
                onClose();
                onGoEvolution();
              }}
              className="inline-flex items-center gap-1.5 rounded-[5px] border border-gold/50 bg-gold/12 px-3 py-1.5 text-[11px] font-semibold text-gold hover:bg-gold hover:text-[var(--gold-ink)]"
            >
              <Trophy className="h-3.5 w-3.5" />
              查看历史回测与参数进化
            </button>
          ) : (
            <span className="text-[11px] text-ink2">共振结果由全部主战策略实时交叉聚合</span>
          )}
          <button
            type="button"
            onClick={onClose}
            className="rounded border border-hairline bg-panel px-3 py-1.5 text-[11px] text-ink1 hover:border-optic"
          >
            关闭
          </button>
        </div>
      </aside>
    </div>
  );
}

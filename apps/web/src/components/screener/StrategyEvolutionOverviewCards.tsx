"use client";

import { fmtPct } from "@/lib/formatters";
import type { EmotionStageKey, StrategyStageCell } from "@/types/terminal";
import { pctTone, type EvolutionKpiSummary } from "./strategyEvolutionUtils";

export function EvolutionKpiStrip({ kpis }: { kpis: EvolutionKpiSummary }) {
  return (
    <div className="grid grid-cols-2 gap-2.5 xl:grid-cols-4">
      <div className="panel-card rounded-[var(--desk-round)] border border-hairline bg-panel px-3 py-2.5">
        <div className="text-[10px] text-ink2">
          {kpis.isOverview ? "领跑模拟仓收益" : "100万模拟仓收益"}
        </div>
        <div className={`font-mono-num tabular-nums mt-1 text-base font-bold ${pctTone(kpis.returnPct)}`}>
          {fmtPct(kpis.returnPct)}
        </div>
        <div className="font-mono-num tabular-nums mt-0.5 text-[10px] text-ink2">
          期末 {kpis.finalWan.toFixed(1)}万 · 最大回撤 {kpis.maxDdPct.toFixed(1)}%
        </div>
      </div>

      <div className="panel-card rounded-[var(--desk-round)] border border-hairline bg-panel px-3 py-2.5">
        <div className="text-[10px] text-ink2">{kpis.primaryWinLabel}</div>
        <div className="font-mono-num tabular-nums mt-1 text-base font-bold text-ink1">
          {kpis.winRate.toFixed(1)}%
        </div>
        <div className="font-mono-num tabular-nums mt-0.5 text-[10px] text-ink2">
          {kpis.isSplitTrail
            ? `均持股 ${kpis.avgHoldDays.toFixed(1)} 日 · ${kpis.exitModeLabel}`
            : kpis.isAuction
              ? `09:25买入当日溢价 ${fmtPct(kpis.avgT0O2cPct)}`
              : `冲高给肉率 ${kpis.meatRate.toFixed(0)}%`}
        </div>
      </div>

      <div className="panel-card rounded-[var(--desk-round)] border border-hairline bg-panel px-3 py-2.5">
        <div className="text-[10px] text-ink2">{kpis.primaryMetricLabel}</div>
        <div className={`font-mono-num tabular-nums mt-1 text-base font-bold ${pctTone(kpis.avgClosePct)}`}>
          {fmtPct(kpis.avgClosePct)}
        </div>
        <div className="font-mono-num tabular-nums mt-0.5 text-[10px] text-ink2">
          已验真样本 {kpis.verifiedPicks} 笔
          {kpis.isOverview ? "（已剔除0样本）" : ""}
        </div>
      </div>

      <div className="panel-card rounded-[var(--desk-round)] border border-hairline bg-panel px-3 py-2.5">
        <div className="text-[10px] text-ink2">
          {kpis.isOverview ? "全池平均大面率" : "次日吃大面率"}
        </div>
        <div
          className={`font-mono-num tabular-nums mt-1 text-base font-bold ${
            kpis.noodleRate >= 22 ? "text-down" : "text-ink1"
          }`}
        >
          {kpis.noodleRate.toFixed(1)}%
        </div>
        <div className="font-mono-num tabular-nums mt-0.5 text-[10px] text-gold">
          {kpis.savedDdPct > 0.2
            ? `情绪控仓少回撤 ${kpis.savedDdPct.toFixed(1)}%`
            : "情绪仓位风控已开启"}
        </div>
      </div>
    </div>
  );
}

export function FocusedEmotionStrip({
  strategyName,
  cells,
  stageFilter,
  currentEmotionStage,
  onSelectStage,
}: {
  strategyName: string;
  cells: StrategyStageCell[];
  stageFilter: string;
  currentEmotionStage?: EmotionStageKey | null;
  onSelectStage: (stage: string) => void;
}) {
  return (
    <section className="panel-card rounded-[var(--desk-round)] border border-hairline bg-panel px-3 py-2">
      <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-[10.5px]">
        <span className="font-semibold text-ink1">
          {strategyName} · 各情绪阶段实测适配（点选过滤下方账单）
        </span>
        {stageFilter !== "ALL" && (
          <button
            type="button"
            onClick={() => onSelectStage("ALL")}
            className="text-[10px] text-optic hover:underline"
          >
            显示全部情绪
          </button>
        )}
      </div>
      <div className="grid grid-cols-3 gap-1.5 sm:grid-cols-6">
        {cells.map((cell) => {
          const active = stageFilter === cell.stage_key;
          const isToday = currentEmotionStage === cell.stage_key;
          return (
            <button
              key={cell.stage_key}
              type="button"
              onClick={() => onSelectStage(active ? "ALL" : cell.stage_key)}
              className={`rounded-md border px-2 py-1.5 text-left transition-colors ${
                active
                  ? "border-optic bg-optic/15"
                  : isToday
                    ? "border-gold/45 bg-gold/10 hover:border-gold"
                    : "border-hairline bg-rail/60 hover:border-optic/40"
              }`}
            >
              <div className="flex items-center justify-between text-[10px]">
                <span className="font-semibold text-ink1">{cell.stage_label}</span>
                {isToday && (
                  <span className="rounded bg-gold px-1 text-[8.5px] font-bold text-[var(--gold-ink)]">
                    今日
                  </span>
                )}
              </div>
              {cell.count === 0 ? (
                <div className="font-mono-num tabular-nums mt-1 text-[10px] text-ink2">无样本</div>
              ) : (
                <div className="font-mono-num tabular-nums mt-1 flex items-baseline justify-between gap-1">
                  <span className={`text-[11px] font-bold ${pctTone(cell.avg_close_pct)}`}>
                    {cell.avg_close_pct >= 0 ? "+" : ""}
                    {cell.avg_close_pct.toFixed(1)}%
                  </span>
                  <span className="text-[9.5px] text-ink2">胜{cell.win_rate.toFixed(0)}%</span>
                </div>
              )}
            </button>
          );
        })}
      </div>
    </section>
  );
}

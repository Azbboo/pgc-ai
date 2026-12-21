"use client";

import { useMemo, useState } from "react";
import type {
  EmotionStageKey,
  StrategyId,
  StrategyPerformancePayload,
  StrategyStageCell,
} from "@/types/terminal";

type MatrixMetricKey = "avg_close_pct" | "win_rate" | "noodle_rate";

interface EmotionStrategyMatrixProps {
  data: StrategyPerformancePayload;
  activeStrategyFilter: string;
  activeStageFilter: string;
  currentStageKey?: EmotionStageKey | null;
  allowedStrategyIds?: Set<string> | null;
  onSelectCell: (strategyId: StrategyId, stageKey: EmotionStageKey) => void;
}

interface HoveredCellInfo {
  strategyId: StrategyId;
  strategyName: string;
  metricLabel: string;
  stageCapPct?: number;
  cell: StrategyStageCell;
}

const METRIC_OPTIONS: Array<{ id: MatrixMetricKey; label: string }> = [
  { id: "avg_close_pct", label: "策略均益" },
  { id: "win_rate", label: "策略胜率" },
  { id: "noodle_rate", label: "大面率" },
];

/** Low-saturation, disciplined tint palette so 11x6 grids remain calm and readable. */
function restrainedCellTone(cell: StrategyStageCell, metric: MatrixMetricKey): string {
  if (cell.count === 0) return "border-hairline/50 bg-subtle/20 text-ink2";
  if (metric === "noodle_rate") {
    if (cell.noodle_rate >= 28) return "border-down/30 bg-down/15 text-down";
    if (cell.noodle_rate <= 10) return "border-up/25 bg-up/10 text-up";
    return "border-hairline bg-panel/75 text-ink1";
  }
  if (metric === "win_rate") {
    if (cell.win_rate >= 60) return "border-up/30 bg-up/15 text-up";
    if (cell.win_rate >= 50) return "border-gold/25 bg-gold/10 text-gold";
    if (cell.win_rate < 42) return "border-down/30 bg-down/15 text-down";
    return "border-hairline bg-panel/75 text-ink1";
  }
  if (cell.avg_close_pct >= 1.8 && cell.win_rate >= 55) {
    return "border-up/30 bg-up/15 text-up";
  }
  if (cell.avg_close_pct >= 0.3 && cell.win_rate >= 48) {
    return "border-gold/25 bg-gold/10 text-gold";
  }
  if (cell.avg_close_pct <= -1.2 || cell.noodle_rate >= 28) {
    return "border-down/30 bg-down/15 text-down";
  }
  return "border-hairline bg-panel/75 text-ink1";
}

function formatPrimaryCellMetric(cell: StrategyStageCell, metric: MatrixMetricKey): string {
  if (metric === "win_rate") return `${cell.win_rate.toFixed(0)}%`;
  if (metric === "noodle_rate") return `${cell.noodle_rate.toFixed(0)}%`;
  return `${cell.avg_close_pct >= 0 ? "+" : ""}${cell.avg_close_pct.toFixed(1)}%`;
}

function formatSubCellMetric(cell: StrategyStageCell, metric: MatrixMetricKey): string {
  if (metric === "avg_close_pct") return `胜${cell.win_rate.toFixed(0)}% · ${cell.count}笔`;
  if (metric === "win_rate") {
    return `${cell.avg_close_pct >= 0 ? "+" : ""}${cell.avg_close_pct.toFixed(1)}% · ${cell.count}笔`;
  }
  return `胜${cell.win_rate.toFixed(0)}% · ${cell.count}笔`;
}

/** Calm, low-noise Emotion Cycle x Strategy Matrix with Today's Stage Highlight & 1-Click Drill-Down. */
export function EmotionStrategyMatrix({
  data,
  activeStrategyFilter,
  activeStageFilter,
  currentStageKey,
  allowedStrategyIds,
  onSelectCell,
}: EmotionStrategyMatrixProps) {
  const [hovered, setHovered] = useState<HoveredCellInfo | null>(null);
  const [metric, setMetric] = useState<MatrixMetricKey>("avg_close_pct");

  const stageCapMap = useMemo(
    () => new Map(data.emotion_stages.map((st) => [st.key, st.cap_pct])),
    [data.emotion_stages]
  );

  const visibleRows = useMemo(() => {
    if (!allowedStrategyIds) return data.heatmap;
    return data.heatmap.filter((r) => allowedStrategyIds.has(r.strategy_id));
  }, [data.heatmap, allowedStrategyIds]);

  return (
    <div className="panel-card pgc-strategy-matrix relative min-w-0 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-[13px] font-semibold text-ink1">
          情绪周期 × 策略适配矩阵 <span className="font-mono-num text-xs text-ink2">{visibleRows.length}</span>
        </h3>

        <div className="flex items-center gap-0.5 rounded-subtle bg-subtle p-0.5 text-[11px]">
          {METRIC_OPTIONS.map((opt) => (
            <button
              key={opt.id}
              type="button"
              aria-pressed={metric === opt.id}
              onClick={() => setMetric(opt.id)}
              className={`rounded-subtle px-2 py-0.5 font-medium transition-colors ${
                metric === opt.id ? "bg-panel font-semibold text-ink1" : "text-ink2 hover:text-ink1"
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>
      </div>

      <div className="flex h-7 items-center gap-3 overflow-x-auto whitespace-nowrap text-[11px] text-ink1">
        {hovered ? (
          <>
            <strong>{hovered.strategyName} · {hovered.cell.stage_label}</strong>
            <span className="font-mono-num">{hovered.cell.count} 笔</span>
            {hovered.cell.count > 0 && (
              <>
                <span className="font-mono-num">胜率 {hovered.cell.win_rate.toFixed(1)}%</span>
                <span className="font-mono-num">
                  {hovered.metricLabel} {hovered.cell.avg_close_pct >= 0 ? "+" : ""}{hovered.cell.avg_close_pct.toFixed(2)}%
                </span>
                <span className="font-mono-num">大面率 {hovered.cell.noodle_rate.toFixed(1)}%</span>
              </>
            )}
            {hovered.stageCapPct != null && <span className="font-mono-num">仓位≤{hovered.stageCapPct}%</span>}
            <span>{hovered.cell.advice}</span>
          </>
        ) : (
          <>
            <span><i className="mr-1 inline-block size-2 rounded-full bg-up" />主推</span>
            <span><i className="mr-1 inline-block size-2 rounded-full bg-gold" />适度</span>
            <span><i className="mr-1 inline-block size-2 rounded-full bg-down" />控仓</span>
          </>
        )}
      </div>

      <div className="overflow-x-auto">
        <table
          className="w-full min-w-[620px] border-separate border-spacing-1 text-center text-[11px]"
          onMouseLeave={() => setHovered(null)}
        >
          <thead>
            <tr className="text-ink2">
              <th className="w-36 px-2 py-1.5 text-left font-medium">策略 / 情绪阶段</th>
              {data.emotion_stages.map((st) => {
                const isToday = currentStageKey === st.key;
                const colActive = hovered?.cell.stage_key === st.key;
                return (
                  <th
                    key={st.key}
                    className={`rounded-subtle px-1.5 py-1.5 font-semibold transition-colors ${
                      isToday
                        ? "border border-gold/45 bg-gold/10 text-gold"
                        : colActive
                          ? "bg-optic/10 text-optic"
                          : ""
                    }`}
                  >
                    <div className="flex items-center justify-center gap-1">
                      <span>{st.label}</span>
                      {isToday && (
                        <span className="rounded-subtle bg-gold px-1 py-0.5 text-[11px] font-bold leading-none text-[var(--gold-ink)]">
                          今日
                        </span>
                      )}
                    </div>
                    <div className="font-mono-num tabular-nums mt-0.5 text-[11px] font-normal text-ink2">
                      仓≤{st.cap_pct}%
                    </div>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {visibleRows.map((row) => {
              const rowFocused = activeStrategyFilter === row.strategy_id;
              const rowHover = hovered?.strategyId === row.strategy_id;
              return (
                <tr key={row.strategy_id}>
                  <td
                    className={`rounded-subtle px-2 py-1.5 text-left transition-colors ${
                      rowFocused
                        ? "bg-optic/15 ring-1 ring-optic/45"
                        : rowHover
                          ? "bg-subtle"
                          : "bg-subtle/45"
                    }`}
                  >
                    <div className={`truncate font-semibold ${rowFocused || rowHover ? "text-optic" : "text-ink1"}`}>
                      {row.strategy_name}
                    </div>
                    <div className="font-mono-num tabular-nums text-[11px] text-ink2">{row.version_tag}</div>
                  </td>
                  {row.cells.map((cell) => {
                    const inspect = () => setHovered({
                      strategyId: row.strategy_id,
                      strategyName: row.strategy_name,
                      metricLabel: row.primary_metric_label || "策略均益",
                      stageCapPct: stageCapMap.get(cell.stage_key),
                      cell,
                    });
                    const selected =
                      activeStrategyFilter === row.strategy_id && activeStageFilter === cell.stage_key;
                    const isTodayCol = currentStageKey === cell.stage_key;
                    const isSelf =
                      hovered?.strategyId === row.strategy_id &&
                      hovered?.cell.stage_key === cell.stage_key;
                    return (
                      <td key={cell.stage_key} className="p-0">
                        <button
                          type="button"
                          onMouseEnter={inspect}
                          onFocus={inspect}
                          onBlur={() => setHovered(null)}
                          aria-label={row.strategy_name + " · " + cell.stage_label + " · " +
                            (cell.count ? formatPrimaryCellMetric(cell, metric) + " · " + cell.count + "笔" : "无样本")}
                          aria-pressed={selected}
                          onClick={() => onSelectCell(row.strategy_id, cell.stage_key)}
                          className={`flex h-12 w-full flex-col items-center justify-center rounded-subtle border px-1 transition-all duration-150 ${restrainedCellTone(
                            cell,
                            metric
                          )} ${
                            selected
                              ? "ring-2 ring-optic"
                              : isSelf
                                ? "ring-1 ring-optic/80"
                                : isTodayCol
                                  ? "ring-1 ring-gold/30"
                                  : "hover:border-optic/50"
                          }`}
                        >
                          {cell.count === 0 ? (
                            <span className="text-[10px] text-ink2">—</span>
                          ) : (
                            <>
                              <span className="font-mono-num tabular-nums text-xs font-bold leading-none">
                                {formatPrimaryCellMetric(cell, metric)}
                              </span>
                              <span className="font-mono-num tabular-nums mt-1 text-[11px] leading-none">
                                {formatSubCellMetric(cell, metric)}
                              </span>
                            </>
                          )}
                        </button>
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

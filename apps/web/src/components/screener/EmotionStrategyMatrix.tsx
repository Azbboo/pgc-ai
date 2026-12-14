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
  versionTag: string;
  stageCapPct: number;
  cell: StrategyStageCell;
}

const METRIC_OPTIONS: Array<{ id: MatrixMetricKey; label: string }> = [
  { id: "avg_close_pct", label: "策略均益" },
  { id: "win_rate", label: "策略胜率" },
  { id: "noodle_rate", label: "大面率" },
];

/** Low-saturation, disciplined tint palette so 11x6 grids remain calm and readable. */
function restrainedCellTone(cell: StrategyStageCell, metric: MatrixMetricKey): string {
  if (cell.count === 0) return "border-hairline/50 bg-subtle/20 text-ink2/50";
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
    <div className="panel-card relative p-3">
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="text-xs font-bold text-ink1">
            情绪周期 × 策略适配矩阵（共 {visibleRows.length} 套策略 · 点击色块直达明细账单）
          </div>
          <div className="text-[10.5px] text-ink2">
            浅红=黄金主推 · 浅金=适度参与 · 浅绿=易吃面需控仓，已高亮标出当前市场情绪阶段列
          </div>
        </div>

        <div className="flex items-center gap-0.5 rounded-md bg-subtle p-0.5 text-[10.5px]">
          {METRIC_OPTIONS.map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() => setMetric(opt.id)}
              className={`rounded px-2 py-0.5 font-medium transition-colors ${
                metric === opt.id ? "bg-panel font-semibold text-ink1" : "text-ink2 hover:text-ink1"
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>
      </div>

      {/* Live Inspection Strip */}
      <div className="mb-2.5 flex min-h-[32px] flex-wrap items-center justify-between gap-2 rounded-md border border-hairline bg-app/60 px-2.5 py-1.5 text-[10.5px]">
        {hovered ? (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-bold text-ink1">{hovered.strategyName}</span>
              <span className="rounded bg-optic/15 px-1.5 py-0.5 text-[10px] font-semibold text-optic">
                {hovered.cell.stage_label}期 · 仓位≤{hovered.stageCapPct}%
              </span>
              <span className="text-ink2">{hovered.cell.advice}</span>
            </div>
            <div className="font-mono-num tabular-nums flex flex-wrap items-center gap-3 text-[10.5px]">
              <span className="text-ink2">
                样本 <strong className="text-ink1">{hovered.cell.count}</strong> 笔
              </span>
              <span className="text-ink2">
                胜率{" "}
                <strong className={hovered.cell.win_rate >= 52 ? "text-up" : "text-ink1"}>
                  {hovered.cell.win_rate.toFixed(1)}%
                </strong>
              </span>
              <span className="text-ink2">
                {data.heatmap.find((r) => r.strategy_id === hovered.strategyId)?.primary_metric_label || "策略均益"}{" "}
                <strong className={hovered.cell.avg_close_pct >= 0 ? "text-up" : "text-down"}>
                  {hovered.cell.avg_close_pct >= 0 ? "+" : ""}
                  {hovered.cell.avg_close_pct.toFixed(2)}%
                </strong>
              </span>
              <span className="text-ink2">
                大面率{" "}
                <strong className={hovered.cell.noodle_rate >= 25 ? "text-down" : "text-gold"}>
                  {hovered.cell.noodle_rate.toFixed(1)}%
                </strong>
              </span>
            </div>
          </>
        ) : (
          <span className="text-[10.5px] text-ink2">
            悬停任意单元格查看完整胜率、大面率与操作建议；点击单元格直接跳转「战绩与账单」查看对应历史标的
          </span>
        )}
      </div>

      <div className="overflow-x-auto">
        <table
          className="w-full min-w-[620px] border-separate border-spacing-1 text-center text-[10.5px]"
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
                    className={`rounded px-1.5 py-1.5 font-semibold transition-colors ${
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
                        <span className="rounded bg-gold px-1 py-0.5 text-[8.5px] font-bold leading-none text-[var(--gold-ink)]">
                          今日
                        </span>
                      )}
                    </div>
                    <div className="font-mono-num tabular-nums mt-0.5 text-[9px] font-normal text-ink2/80">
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
                    className={`rounded px-2 py-1.5 text-left transition-colors ${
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
                    <div className="font-mono-num tabular-nums text-[9px] text-ink2">{row.version_tag}</div>
                  </td>
                  {row.cells.map((cell) => {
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
                          onMouseEnter={() =>
                            setHovered({
                              strategyId: row.strategy_id,
                              strategyName: row.strategy_name,
                              versionTag: row.version_tag,
                              stageCapPct: stageCapMap.get(cell.stage_key) ?? 50,
                              cell,
                            })
                          }
                          onClick={() => onSelectCell(row.strategy_id, cell.stage_key)}
                          className={`flex h-12 w-full flex-col items-center justify-center rounded border px-1 transition-all duration-150 ${restrainedCellTone(
                            cell,
                            metric
                          )} ${
                            selected
                              ? "ring-2 ring-optic"
                              : isSelf
                                ? "ring-1 ring-optic/80 brightness-110"
                                : isTodayCol
                                  ? "ring-1 ring-gold/30"
                                  : "hover:border-optic/50"
                          }`}
                        >
                          {cell.count === 0 ? (
                            <span className="text-[10px] opacity-60">—</span>
                          ) : (
                            <>
                              <span className="font-mono-num tabular-nums text-[11.5px] font-bold leading-none">
                                {formatPrimaryCellMetric(cell, metric)}
                              </span>
                              <span className="font-mono-num tabular-nums mt-1 text-[9px] leading-none opacity-80">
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

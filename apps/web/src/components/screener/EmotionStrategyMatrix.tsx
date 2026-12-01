"use client";

import { useState } from "react";
import type { EmotionStageKey, StrategyId, StrategyPerformancePayload, StrategyStageCell } from "@/types/terminal";

interface EmotionStrategyMatrixProps {
  data: StrategyPerformancePayload;
  activeStrategyFilter: string;
  activeStageFilter: string;
  onSelectCell: (strategyId: StrategyId, stageKey: EmotionStageKey) => void;
}

interface HoveredCellInfo {
  strategyId: StrategyId;
  strategyName: string;
  versionTag: string;
  stageCapPct: number;
  cell: StrategyStageCell;
}

function cellTone(cell: StrategyStageCell): string {
  if (cell.count === 0) return "bg-subtle/40 text-ink2/60 border-hairline";
  if (cell.avg_close_pct >= 1.8 && cell.win_rate >= 55) {
    return "bg-gradient-to-b from-up/28 to-up/16 text-up border-up/45";
  }
  if (cell.avg_close_pct >= 0.3 && cell.win_rate >= 48) {
    return "bg-gradient-to-b from-gold/24 to-gold/14 text-gold border-gold/40";
  }
  if (cell.avg_close_pct <= -1.2 || cell.noodle_rate >= 28) {
    return "bg-gradient-to-b from-down/26 to-down/15 text-down border-down/45";
  }
  return "bg-gradient-to-b from-optic/16 to-optic/8 text-ink1 border-optic/30";
}

/** Optical 6x6 Emotion Cycle x Strategy Win-Rate & Return Matrix with Crosshair Highlight & Glass HUD. */
export function EmotionStrategyMatrix({
  data,
  activeStrategyFilter,
  activeStageFilter,
  onSelectCell,
}: EmotionStrategyMatrixProps) {
  const [hovered, setHovered] = useState<HoveredCellInfo | null>(null);

  const stageCapMap = new Map(data.emotion_stages.map((st) => [st.key, st.cap_pct]));

  return (
    <div className="panel-card relative p-3">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="text-xs font-bold text-ink1">
            情绪周期 × 6大策略胜率热力矩阵（一眼看清什么行情用哪套、何时该空仓）
          </div>
          <div className="text-[10px] text-ink2">
            悬停格子看精细胜率与大面率，点击任意色块自动下钻筛选历史实盘验真明细
          </div>
        </div>
        <div className="flex items-center gap-1.5 text-[10px]">
          <span className="rounded border border-up/35 bg-up/15 px-1.5 py-0.5 font-semibold text-up">
            红=黄金主推
          </span>
          <span className="rounded border border-gold/35 bg-gold/15 px-1.5 py-0.5 font-semibold text-gold">
            金=适度参与
          </span>
          <span className="rounded border border-down/35 bg-down/15 px-1.5 py-0.5 font-semibold text-down">
            绿=易吃面空仓
          </span>
        </div>
      </div>

      {/* Live Hover Inspection Strip (Zero Native OS Tooltip, Never Blocks Matrix Cells) */}
      <div className="mb-2 flex min-h-[30px] flex-wrap items-center justify-between gap-2 rounded-md border border-hairline bg-app/65 px-2.5 py-1 text-[10.5px]">
        {hovered ? (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-bold text-ink1">{hovered.strategyName}</span>
              <span className="rounded bg-optic/15 px-1.5 py-0.5 text-[10px] font-semibold text-optic">
                {hovered.cell.stage_label}期 · 建议仓位 ≤{hovered.stageCapPct}%
              </span>
              <span className="text-ink2">{hovered.cell.advice}</span>
            </div>
            <div className="font-mono-num flex items-center gap-3 text-[10.5px]">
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
                次日均益{" "}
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
          <span className="text-[10px] text-ink2">
            将鼠标移至下方任意策略 × 情绪格，即可锁定行列十字联动并查看完整胜率、次日均益与大面风控建议
          </span>
        )}
      </div>

      <div className="overflow-x-auto">
        <table
          className="w-full min-w-[600px] border-separate border-spacing-1 text-center text-[10.5px]"
          onMouseLeave={() => setHovered(null)}
        >
          <thead>
            <tr className="text-ink2">
              <th className="w-28 px-2 py-1 text-left font-medium">策略 / 情绪阶段</th>
              {data.emotion_stages.map((st) => {
                const colActive = hovered?.cell.stage_key === st.key;
                return (
                  <th
                    key={st.key}
                    className={`rounded px-1.5 py-1 font-semibold transition-colors ${
                      colActive ? "bg-optic/15 text-optic" : ""
                    }`}
                  >
                    <div>{st.label}</div>
                    <div className="font-mono-num text-[9px] font-normal text-ink2/80">
                      仓≤{st.cap_pct}%
                    </div>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {data.heatmap.map((row) => {
              const rowActive = hovered?.strategyId === row.strategy_id;
              return (
                <tr key={row.strategy_id}>
                  <td
                    className={`rounded px-2 py-1.5 text-left transition-colors ${
                      rowActive ? "bg-optic/15 ring-1 ring-optic/40" : "bg-subtle/60"
                    }`}
                  >
                    <div className={`font-bold ${rowActive ? "text-optic" : "text-ink1"}`}>
                      {row.strategy_name}
                    </div>
                    <div className="font-mono-num text-[9px] text-ink2">{row.version_tag}</div>
                  </td>
                  {row.cells.map((cell) => {
                    const selected =
                      activeStrategyFilter === row.strategy_id && activeStageFilter === cell.stage_key;
                    const isSelf =
                      hovered?.strategyId === row.strategy_id &&
                      hovered?.cell.stage_key === cell.stage_key;
                    const inCrosshair =
                      hovered &&
                      !isSelf &&
                      (hovered.strategyId === row.strategy_id ||
                        hovered.cell.stage_key === cell.stage_key);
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
                          className={`flex h-12 w-full flex-col items-center justify-center rounded border px-1 transition-all duration-150 ${cellTone(
                            cell
                          )} ${
                            selected
                              ? "ring-2 ring-optic"
                              : isSelf
                              ? "scale-[1.03] shadow-md ring-1 ring-optic/80 brightness-110"
                              : inCrosshair
                              ? "brightness-105"
                              : hovered
                              ? "opacity-75"
                              : "hover:brightness-110"
                          }`}
                        >
                          {cell.count === 0 ? (
                            <span className="text-[9.5px]">—</span>
                          ) : (
                            <>
                              <span className="font-mono-num text-[11px] font-bold leading-none">
                                {cell.avg_close_pct >= 0 ? "+" : ""}
                                {cell.avg_close_pct.toFixed(1)}%
                              </span>
                              <span className="font-mono-num mt-0.5 text-[9px] opacity-90">
                                胜{cell.win_rate.toFixed(0)}% · {cell.count}笔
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

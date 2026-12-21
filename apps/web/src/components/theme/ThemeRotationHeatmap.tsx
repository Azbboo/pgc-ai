"use client";

import { useTerminalTooltip } from "./useThemeHelpers";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { ThemeWorkspacePayload } from "@/types/terminal";

interface Props {
  dates: ThemeWorkspacePayload["rotation_dates"];
  matrix: ThemeWorkspacePayload["rotation_20d"];
  activeTradeDate: string;
}

function heatTone(heat: number): { bg: string; txt: string; label: string } {
  if (heat >= 3) return { bg: "bg-up/85", txt: "text-white", label: "+3 主线高潮" };
  if (heat === 2) return { bg: "bg-up/50", txt: "text-ink1", label: "+2 主升推进" };
  if (heat === 1) return { bg: "bg-gold/35", txt: "text-ink1", label: "+1 试探修复" };
  if (heat === 0) return { bg: "bg-subtle", txt: "text-ink2", label: "0 分歧震荡" };
  if (heat === -1) return { bg: "bg-down/40", txt: "text-ink1", label: "-1 分化走弱" };
  return { bg: "bg-purpleWarn/65", txt: "text-white", label: "-2 退潮急杀" };
}

export function ThemeRotationHeatmap({ dates, matrix, activeTradeDate }: Props) {
  const rollingDays = useTerminalStore((s) => s.rollingDays);
  const setDayIdx = useTerminalStore((s) => s.setDayIdx);
  const setActiveThemeId = useTerminalStore((s) => s.setActiveThemeId);
  const { hovered, setHovered } = useTerminalTooltip();

  const jumpToDate = (iso: string, themeId: string) => {
    const idx = rollingDays.findIndex((d) => d.iso === iso);
    if (idx >= 0) setDayIdx(idx);
    setActiveThemeId(themeId);
  };

  return (
    <section className="panel-card p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-ink1">
            滚动近 20 交易日 × 6 大核心题材轮动热力矩阵
          </h2>
          <p className="text-[11px] text-ink2">
            悬停查看当日催化批注与净流入，点击任意热力格同步拨动全站 20 日时光机截面
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-[10px] text-ink2">
          <span className="flex items-center gap-1">
            <i className="inline-block h-2.5 w-2.5 rounded-subtle bg-up/85" /> +3 高潮
          </span>
          <span className="flex items-center gap-1">
            <i className="inline-block h-2.5 w-2.5 rounded-subtle bg-gold/40" /> +1 修复
          </span>
          <span className="flex items-center gap-1">
            <i className="inline-block h-2.5 w-2.5 rounded-subtle bg-down/45" /> -1 分化
          </span>
          <span className="flex items-center gap-1">
            <i className="inline-block h-2.5 w-2.5 rounded-subtle bg-purpleWarn/65" /> -2 退潮急杀
          </span>
        </div>
      </div>

      {/* Hover inspector strip */}
      <div className="subtle-card mb-3 flex min-h-8 flex-wrap items-center justify-between gap-2 px-3 py-1.5 text-xs">
        {hovered ? (
          <>
            <div className="flex items-center gap-2">
              <span className="font-mono-num font-semibold text-optic">{hovered.trade_date}</span>
              <span className="font-semibold text-ink1">{hovered.theme_name}</span>
              <span
                className={`font-mono-num font-semibold ${
                  hovered.gain_pct >= 0 ? "text-up" : "text-down"
                }`}
              >
                {hovered.gain_pct >= 0 ? "+" : ""}
                {hovered.gain_pct.toFixed(2)}%
              </span>
              <span className="font-mono-num text-ink2">
                净额 {hovered.net_inflow_yi >= 0 ? "+" : ""}
                {hovered.net_inflow_yi.toFixed(1)}亿
              </span>
            </div>
            <span className="truncate text-[11px] text-ink2">{hovered.catalyst}</span>
          </>
        ) : (
          <span className="text-[11px] text-ink2">
            移动鼠标至下方任意 20×6 热力格查看板块轮动催化与净额详情
          </span>
        )}
      </div>

      <div className="overflow-x-auto">
        <table className="w-full min-w-[780px] border-separate border-spacing-1 text-center text-[11px]">
          <thead>
            <tr>
              <th className="w-28 text-left font-medium text-ink2">题材阵营</th>
              {dates.map((d) => (
                <th
                  key={d.iso}
                  className={`font-mono-num px-1 py-1 text-[10px] font-medium ${
                    d.iso === activeTradeDate ? "rounded-subtle bg-optic/20 text-optic" : "text-ink2"
                  }`}
                >
                  {d.mmdd}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {matrix.map((row) => (
              <tr key={row.theme_id}>
                <td className="pr-2 text-left text-xs font-medium text-ink1">{row.theme_name}</td>
                {row.days.map((cell) => {
                  const tone = heatTone(cell.heat);
                  const isSelected = cell.trade_date === activeTradeDate;
                  return (
                    <td key={cell.trade_date} className="p-0">
                      <button
                        type="button"
                        onMouseEnter={() =>
                          setHovered({
                            theme_name: row.theme_name,
                            trade_date: cell.trade_date,
                            gain_pct: cell.gain_pct,
                            net_inflow_yi: cell.net_inflow_yi,
                            catalyst: cell.catalyst,
                          })
                        }
                        onClick={() => jumpToDate(cell.trade_date, row.theme_id)}
                        title={`${row.theme_name} ${cell.trade_date} · ${tone.label}`}
                        className={`font-mono-num flex h-7 w-full items-center justify-center rounded-subtle text-[10px] font-semibold transition-transform hover:scale-105 ${
                          tone.bg
                        } ${tone.txt} ${isSelected ? "ring-2 ring-optic" : ""}`}
                      >
                        {cell.heat > 0 ? `+${cell.heat}` : cell.heat}
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

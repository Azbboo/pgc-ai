"use client";

import { reviewMetric } from "@/lib/reviewMetric";
import { AlertTriangle, Bomb, FlameKindling, ShieldAlert, TrendingDown } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { NoodleWarningsSection } from "@/types/terminal";

interface NoodleWarningPanelProps {
  data: NoodleWarningsSection;
  sopPicks?: string[];
  onAddToPlan?: (symbol: string, name: string) => void;
  onSelectStock: (symbol: string) => void;
}

/**
 * Left Sub-Tab 3: Loss-Effect & "Big Noodle" Trap Scanner.
 * Shows veteran traders exactly HOW people lost money today:
 * 1. Broken Limit-Up Boards (炸板大面)
 * 2. Limit-Downs & High-Board Nukes (跌停与高标核按钮)
 * 3. Deep Intraday Upper-Shadow Retrace Traps (冲高回落大面)
 */
export function NoodleWarningPanel({
  data,
  sopPicks = [],
  onAddToPlan,
  onSelectStock,
}: NoodleWarningPanelProps) {
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const st = data.noodle_stats;

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-app text-xs">
      {/* Loss-Effect Summary Header */}
      <div className="border-b border-hairline bg-rail px-3.5 py-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 font-bold text-ink1">
            <ShieldAlert className="h-3.5 w-3.5 text-down" />
            今日亏钱效应与避雷复盘
          </div>
          <div className="font-mono-num flex flex-wrap items-center gap-1.5 text-[10.5px]">
            <span className="rounded border border-gold/40 bg-gold/10 px-1.5 py-0.5 text-gold">
              炸板 {reviewMetric(st.broken_count, 0, "家")}
            </span>
            <span className="rounded border border-down/50 bg-down/15 px-1.5 py-0.5 text-down">
              跌停 {reviewMetric(st.dt_count, 0, "家")}
            </span>
            <span className="rounded border border-down/40 bg-down/10 px-1.5 py-0.5 text-down">
              高标核按钮 {st.high_nuke_count}家
            </span>
            <span className="rounded border border-purpleWarn/45 bg-purpleWarn/10 px-1.5 py-0.5 text-purpleWarn">
              冲高深面 {reviewMetric(st.deep_retrace_count, 0, "家")}
            </span>
          </div>
        </div>
        <p className="mt-1.5 text-[11px] leading-snug text-ink2">{data.loss_summary}</p>
      </div>

      {/* 3-Column High-Density Trap Columns */}
      <div className="grid min-h-0 flex-1 grid-cols-1 divide-y divide-hairline overflow-y-auto xl:grid-cols-3 xl:divide-x xl:divide-y-0 xl:overflow-hidden">
        {/* Column 1: Broken Limit-Up Boards */}
        <div className="flex min-h-0 flex-col overflow-hidden">
          <div className="flex items-center justify-between border-b border-hairline bg-panel px-3 py-1.5 text-[11px] font-bold text-gold">
            <span className="flex items-center gap-1">
              <FlameKindling className="h-3.5 w-3.5" />
              炸板大面榜
            </span>
            <span className="font-mono-num text-[10px] font-normal text-ink2">
              {data.broken_boards.length} 只代表
            </span>
          </div>
          <div className="min-h-0 flex-1 divide-y divide-hairline overflow-y-auto">
            {data.broken_boards.length === 0 ? (
              <div className="py-10 text-center text-[11px] text-ink2">当日暂无显著炸板大面标的</div>
            ) : (
              data.broken_boards.map((item) => (
                <div
                  key={item.symbol}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: item.symbol, name: item.name });
                  }}
                  className="space-y-1 px-3 py-2 hover:bg-subtle/40"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-1.5">
                      <button
                        type="button"
                        data-preview-symbol={item.symbol} data-stock-name={item.name}
                        onClick={() => onSelectStock(item.symbol)}
                        className="truncate font-bold text-ink1 hover:text-optic"
                      >
                        {item.name}
                      </button>
                      <span className="font-mono-num text-[10px] text-ink2">{item.code}</span>
                      <span className="shrink-0 rounded bg-gold/15 px-1 py-0.5 text-[9.5px] font-semibold text-gold">
                        {item.risk_tag}
                      </span>
                    </div>
                    <div className="flex shrink-0 items-center gap-1.5">
                      <span
                        className={`font-mono-num shrink-0 font-bold ${
                          item.pct_chg >= 0 ? "text-up" : "text-down"
                        }`}
                      >
                        {fmtPct(item.pct_chg)}
                      </span>
                      {onAddToPlan && (
                        <button
                          type="button"
                          onClick={() => onAddToPlan(item.symbol, item.name)}
                          title={
                            item.pct_chg >= 0
                              ? "炸板收红承接良好，一键转入明日反包观察计划"
                              : "加入明日计划观察次日弱转强修复"
                          }
                          className={`rounded px-1.5 py-0.5 text-[9.5px] font-semibold transition-colors ${
                            sopPicks.includes(item.symbol)
                              ? "bg-gold/15 text-gold"
                              : item.pct_chg >= 0
                              ? "bg-gold/20 text-gold hover:bg-gold hover:text-slate-950"
                              : "bg-optic/15 text-optic hover:bg-optic hover:text-slate-950"
                          }`}
                        >
                          {sopPicks.includes(item.symbol) ? "已加" : item.pct_chg >= 0 ? "+反包" : "+计划"}
                        </button>
                      )}
                    </div>
                  </div>
                  <div className="font-mono-num flex items-center gap-2 text-[10px] text-ink2">
                    <span>首封 {item.first_time}</span>
                    <span>开板 {item.open_times}次</span>
                    <span className="text-down">高点回撤 {item.high_drawdown_pct.toFixed(1)}%</span>
                    <span>{item.amount_yi.toFixed(1)}亿</span>
                  </div>
                  <p className="text-[10.5px] leading-snug text-ink2">{item.trap_reason}</p>
                </div>
              ))
            )}
          </div>
        </div>

        {/* Column 2: Limit-Downs & High-Board Nukes */}
        <div className="flex min-h-0 flex-col overflow-hidden">
          <div className="flex items-center justify-between border-b border-hairline bg-panel px-3 py-1.5 text-[11px] font-bold text-down">
            <span className="flex items-center gap-1">
              <Bomb className="h-3.5 w-3.5" />
              跌停与高标核按钮
            </span>
            <span className="font-mono-num text-[10px] font-normal text-ink2">
              {data.limit_downs_and_nukes.length} 只代表
            </span>
          </div>
          <div className="min-h-0 flex-1 divide-y divide-hairline overflow-y-auto">
            {data.limit_downs_and_nukes.length === 0 ? (
              <div className="py-10 text-center text-[11px] text-ink2">
                当日无跌停或高标断板核按钮，市场无极端恐慌源
              </div>
            ) : (
              data.limit_downs_and_nukes.map((item) => (
                <div
                  key={item.symbol}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: item.symbol, name: item.name });
                  }}
                  className="space-y-1 px-3 py-2 hover:bg-subtle/40"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-1.5">
                      <button
                        type="button"
                        data-preview-symbol={item.symbol} data-stock-name={item.name}
                        onClick={() => onSelectStock(item.symbol)}
                        className="truncate font-bold text-ink1 hover:text-optic"
                      >
                        {item.name}
                      </button>
                      <span className="font-mono-num text-[10px] text-ink2">{item.code}</span>
                      <span className="shrink-0 rounded bg-down/15 px-1 py-0.5 text-[9.5px] font-semibold text-down">
                        {item.risk_tag}
                      </span>
                    </div>
                    <div className="flex shrink-0 items-center gap-1.5">
                      <span className="font-mono-num shrink-0 font-bold text-down">
                        {fmtPct(item.pct_chg)}
                      </span>
                      {onAddToPlan && (
                        <button
                          type="button"
                          onClick={() => onAddToPlan(item.symbol, item.name)}
                          title="加入明日观察计划（盯次日是否超预期弱转强）"
                          className={`rounded px-1.5 py-0.5 text-[9.5px] font-semibold transition-colors ${
                            sopPicks.includes(item.symbol)
                              ? "bg-gold/15 text-gold"
                              : "bg-subtle text-ink2 hover:bg-optic hover:text-slate-950"
                          }`}
                        >
                          {sopPicks.includes(item.symbol) ? "已加" : "+计划"}
                        </button>
                      )}
                    </div>
                  </div>
                  <div className="flex items-center gap-2 text-[10px] text-ink2">
                    <span>{item.industry}</span>
                    {item.amount_yi > 0 && (
                      <span className="font-mono-num">成交 {item.amount_yi.toFixed(1)}亿</span>
                    )}
                  </div>
                  <p className="text-[10.5px] leading-snug text-ink2">{item.trap_reason}</p>
                </div>
              ))
            )}
          </div>
        </div>

        {/* Column 3: Deep Intraday Retrace Traps */}
        <div className="flex min-h-0 flex-col overflow-hidden">
          <div className="flex items-center justify-between border-b border-hairline bg-panel px-3 py-1.5 text-[11px] font-bold text-purpleWarn">
            <span className="flex items-center gap-1">
              <TrendingDown className="h-3.5 w-3.5" />
              日内冲高回落大面榜
            </span>
            <span className="font-mono-num text-[10px] font-normal text-ink2">
              {data.deep_retrace_traps.length} 只代表
            </span>
          </div>
          <div className="min-h-0 flex-1 divide-y divide-hairline overflow-y-auto">
            {data.deep_retrace_traps.length === 0 ? (
              <div className="py-10 text-center text-[11px] text-ink2">当日暂无显著冲高深幅回落套人标的</div>
            ) : (
              data.deep_retrace_traps.map((item) => (
                <div
                  key={item.symbol}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: item.symbol, name: item.name });
                  }}
                  className="space-y-1 px-3 py-2 hover:bg-subtle/40"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-1.5">
                      <button
                        type="button"
                        data-preview-symbol={item.symbol} data-stock-name={item.name}
                        onClick={() => onSelectStock(item.symbol)}
                        className="truncate font-bold text-ink1 hover:text-optic"
                      >
                        {item.name}
                      </button>
                      <span className="font-mono-num text-[10px] text-ink2">{item.code}</span>
                      {item.meta_warn && (
                        <span className="inline-flex shrink-0 items-center gap-0.5 rounded bg-purpleWarn/15 px-1 py-0.5 text-[9.5px] font-semibold text-purpleWarn">
                          <AlertTriangle className="h-2.5 w-2.5" />
                          情绪退潮
                        </span>
                      )}
                    </div>
                    <span className="font-mono-num shrink-0 font-bold text-down">
                      回撤 {item.drawdown_pct.toFixed(1)}%
                    </span>
                  </div>
                  <div className="font-mono-num flex items-center gap-2 text-[10px] text-ink2">
                    <span className="text-up">最高 +{item.high_pct.toFixed(1)}%</span>
                    <span>➔</span>
                    <span className={item.pct_chg >= 0 ? "text-up" : "text-down"}>
                      收盘 {fmtPct(item.pct_chg)}
                    </span>
                    <span>{item.amount_yi.toFixed(1)}亿</span>
                  </div>
                  <p className="text-[10.5px] leading-snug text-ink2">{item.trap_reason}</p>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

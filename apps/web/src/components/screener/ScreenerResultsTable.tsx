"use client";

import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/useTerminalStore";
import type {
  KolBatchBadgeItem,
  ResearchPoolItem,
  StockContextMenuState,
  StrategyArenaPickItem,
} from "@/types/terminal";

export type ScreenerSortCol = "score" | "pct_chg" | "amount_yi" | "sector_zt_count";

export function gradeBadgeClass(grade: ResearchPoolItem["ai_grade"]) {
  if (grade === "S") return "border-up/60 bg-up/15 text-up";
  if (grade === "A") return "border-optic/60 bg-optic/15 text-optic";
  if (grade === "B") return "border-gold/50 bg-gold/15 text-gold";
  return "border-down/50 bg-down/15 text-down";
}

interface ScreenerResultsTableProps {
  items: StrategyArenaPickItem[];
  selectedSyms: string[];
  inPoolSet: Set<string>;
  analyzing: boolean;
  sortCol: ScreenerSortCol;
  sortAsc: boolean;
  arenaQueue: QuickViewQueueContext;
  kolBadges?: Record<string, KolBatchBadgeItem>;
  onToggleSort: (col: ScreenerSortCol) => void;
  onToggleSelect: (sym: string) => void;
  onSelectStock: (symbol: string, jumpToWatch: boolean, queueCtx?: QuickViewQueueContext) => void;
  onOpenContextMenu: (ctx: StockContextMenuState) => void;
  onOpenDualCompare: (symbol: string) => void;
  onOpenDrill: (symbol: string) => void;
  onAddBattlePlan: (symbols: string[]) => void;
}

export function ScreenerResultsTable({
  items,
  selectedSyms,
  inPoolSet,
  analyzing,
  sortCol,
  sortAsc,
  arenaQueue,
  kolBadges,
  onToggleSort,
  onToggleSelect,
  onSelectStock,
  onOpenContextMenu,
  onOpenDualCompare,
  onOpenDrill,
  onAddBattlePlan,
}: ScreenerResultsTableProps) {
  return (
    <div className="panel-card overflow-x-auto">
      <table className="w-full min-w-[780px] text-left text-xs">
        <thead className="border-b border-hairline bg-subtle/60 text-[11px] text-ink2">
          <tr>
            <th className="w-8 px-2.5 py-2 text-center">选</th>
            <th className="px-2.5 py-2 font-medium">
              <button
                type="button"
                onClick={() => onToggleSort("score")}
                className={`inline-flex items-center gap-1 transition-colors hover:text-ink1 ${
                  sortCol === "score" ? "font-bold text-optic" : ""
                }`}
              >
                标的 / 板块 / 评级
                {sortCol === "score" ? (
                  sortAsc ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />
                ) : (
                  <ArrowUpDown className="h-3 w-3 opacity-45" />
                )}
              </button>
            </th>
            <th className="px-2.5 py-2 text-right font-medium">
              <button
                type="button"
                onClick={() => onToggleSort("pct_chg")}
                className={`inline-flex items-center justify-end gap-1 transition-colors hover:text-ink1 ${
                  sortCol === "pct_chg" ? "font-bold text-optic" : ""
                }`}
              >
                现价 / 涨幅
                {sortCol === "pct_chg" ? (
                  sortAsc ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />
                ) : (
                  <ArrowUpDown className="h-3 w-3 opacity-45" />
                )}
              </button>
            </th>
            <th className="px-2.5 py-2 text-right font-medium">
              <button
                type="button"
                onClick={() => onToggleSort("amount_yi")}
                className={`inline-flex items-center justify-end gap-1 transition-colors hover:text-ink1 ${
                  sortCol === "amount_yi" ? "font-bold text-optic" : ""
                }`}
              >
                成交额 / 板块涨停
                {sortCol === "amount_yi" ? (
                  sortAsc ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />
                ) : (
                  <ArrowUpDown className="h-3 w-3 opacity-45" />
                )}
              </button>
            </th>
            <th className="px-2.5 py-2 font-medium">策略信号与股民白话解读</th>
            <th className="px-2.5 py-2 text-right font-medium">操作</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-hairline">
          {items.length === 0 ? (
            <tr>
              <td colSpan={6} className="py-10 text-center text-ink2">
                今日该策略暂无符合严格条件的标的，可切换其他策略查看或查看战绩进化复盘。
              </td>
            </tr>
          ) : (
            items.map((it) => {
              const checked = selectedSyms.includes(it.symbol);
              const inPool = inPoolSet.has(it.symbol);
              return (
                <tr
                  key={it.symbol}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    onOpenContextMenu({ x: e.clientX, y: e.clientY, symbol: it.symbol, name: it.name });
                  }}
                  className="group transition-colors duration-150 hover:bg-subtle/60"
                >
                  <td className="px-2.5 py-2 text-center">
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => onToggleSelect(it.symbol)}
                      className="h-3.5 w-3.5 cursor-pointer accent-optic"
                    />
                  </td>
                  <td className="px-2.5 py-2">
                    <div className="flex items-center gap-1.5">
                      <span
                        className={`rounded border px-1 py-0.5 text-[9.5px] font-bold ${gradeBadgeClass(
                          it.grade
                        )}`}
                      >
                        {it.grade}·{it.score.toFixed(0)}
                      </span>
                      <button
                        type="button"
                        onClick={() => onSelectStock(it.symbol, true, arenaQueue)}
                        className="whitespace-nowrap font-bold text-ink1 hover:text-optic"
                      >
                        {it.name}
                      </button>
                      <span className="font-mono-num text-[10px] text-ink2">{it.code}</span>
                    </div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-1 text-[10px] text-ink2">
                      <span>{it.industry}</span>
                      {it.quadrant.sweet && (
                        <span className="rounded bg-gold/15 px-1 font-semibold text-gold">★甜区</span>
                      )}
                      {it.sector_countertrend_exempt && (
                        <span
                          title="所属超级主线逆势走强，趋势轮动轨豁免短线退潮一刀切"
                          className="rounded border border-optic/40 bg-optic/10 px-1 font-semibold text-optic"
                        >
                          逆势豁免
                        </span>
                      )}
                      {it.lhb_auth_badge && (
                        <span className="rounded bg-subtle px-1 font-medium text-ink1">
                          {it.lhb_auth_badge}
                        </span>
                      )}
                      {it.fundamental_warnings && it.fundamental_warnings.length > 0 && (
                        <span
                          title={it.fundamental_warnings.join("；")}
                          className="rounded border border-gold/50 bg-gold/15 px-1 font-semibold text-gold"
                        >
                          基本面提示
                        </span>
                      )}
                      {(() => {
                        const kb = kolBadges?.[it.symbol.toUpperCase()];
                        if (!kb) return null;
                        const cnt = kb.real_count > 0 ? kb.real_count : kb.ai_count;
                        if (cnt <= 0) return null;
                        const isReal = kb.real_count > 0;
                        return (
                          <button
                            type="button"
                            onClick={() => onSelectStock(it.symbol, true, arenaQueue)}
                            title={`看多${kb.bull} / 低吸${kb.pullback} / 分歧${kb.diverge} / 避险${kb.bear}`}
                            className={`font-mono-num rounded border px-1 font-semibold ${
                              isReal
                                ? "border-up/40 bg-up/10 text-up hover:bg-up/20"
                                : "border-optic/40 bg-optic/10 text-optic hover:bg-optic/20"
                            }`}
                          >
                            {isReal ? `大V·${cnt}评` : `流派·${cnt}评`}
                          </button>
                        );
                      })()}
                    </div>
                  </td>
                  <td className="font-mono-num px-2.5 py-2 text-right">
                    <div className="font-semibold text-ink1">{fmtPrice(it.price)}</div>
                    <div className={it.pct_chg >= 0 ? "text-up" : "text-down"}>
                      {fmtPct(it.pct_chg)}
                    </div>
                  </td>
                  <td className="font-mono-num px-2.5 py-2 text-right">
                    <div className="font-semibold text-ink1">{it.amount_yi.toFixed(1)}亿</div>
                    <div className="text-[10px] text-ink2">
                      {it.sector_zt_count > 0 ? `板块 ${it.sector_zt_count} 涨停` : "独立走强"}
                    </div>
                  </td>
                  <td className="px-2.5 py-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="inline-block rounded bg-optic/15 px-1.5 py-0.5 text-[10px] font-semibold text-optic">
                        {it.signal_tag}
                      </span>
                      {typeof it.factors?.seal_status === "string" && (
                        <span
                          className={`font-mono-num inline-block rounded border px-1.5 py-0.5 text-[9.5px] font-semibold ${
                            it.factors.break_risk === "高"
                              ? "border-down/45 bg-down/10 text-down"
                              : it.factors.break_risk === "中"
                              ? "border-gold/45 bg-gold/10 text-gold"
                              : "border-up/45 bg-up/10 text-up"
                          }`}
                        >
                          封成比 {Number(it.factors.fd_ratio_pct ?? 0).toFixed(1)}% ·{" "}
                          {String(it.factors.seal_status)}
                        </span>
                      )}
                      {Array.isArray(it.matched_strategies) &&
                        it.matched_strategies.map((ms) => (
                          <span
                            key={ms.strategy_id}
                            className="inline-block rounded border border-gold/40 bg-gold/10 px-1.5 py-0.5 text-[9.5px] font-semibold text-gold"
                          >
                            {ms.short_name} · {ms.score.toFixed(0)}
                          </span>
                        ))}
                      {Number(it.factors?.sector_break_cnt ?? 0) > 0 && (
                        <span className="font-mono-num inline-block rounded border border-down/40 bg-down/10 px-1.5 py-0.5 text-[9.5px] font-semibold text-down">
                          板块炸{Number(it.factors?.sector_break_cnt)}家
                        </span>
                      )}
                    </div>
                    <p className="mt-1 text-[11px] text-ink2">{it.reason_brief}</p>
                  </td>
                  <td className="px-2.5 py-2 text-right">
                    <div className="flex items-center justify-end gap-1">
                      <button
                        type="button"
                        onClick={() => onOpenDualCompare(it.symbol)}
                        className="whitespace-nowrap rounded border border-hairline bg-subtle/80 px-1.5 py-1 text-[10px] text-ink2 opacity-0 transition-opacity duration-150 hover:border-optic/60 hover:text-optic group-hover:opacity-100"
                      >
                        对比
                      </button>
                      <button
                        type="button"
                        onClick={() => onOpenDrill(it.symbol)}
                        className="whitespace-nowrap rounded border border-hairline bg-subtle/80 px-1.5 py-1 text-[10px] text-ink2 opacity-0 transition-opacity duration-150 hover:border-gold/60 hover:text-gold group-hover:opacity-100"
                      >
                        练盘
                      </button>
                      <button
                        type="button"
                        onClick={() => onSelectStock(it.symbol, true, arenaQueue)}
                        className="whitespace-nowrap rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 hover:border-optic"
                      >
                        看K线
                      </button>
                      <button
                        type="button"
                        disabled={analyzing}
                        onClick={() => onAddBattlePlan([it.symbol])}
                        className={`whitespace-nowrap rounded px-2 py-1 text-[11px] font-medium ${
                          inPool
                            ? "bg-gold/15 text-gold"
                            : "bg-optic/15 text-optic hover:bg-optic hover:text-slate-950"
                        }`}
                      >
                        {inPool ? "重评" : "+作战"}
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })
          )}
        </tbody>
      </table>
    </div>
  );
}

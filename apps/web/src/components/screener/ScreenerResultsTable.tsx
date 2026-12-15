"use client";

import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { researchHref, replayStock } from "@/components/theme/discoveryRoute";
import { CandidateEvidence } from "./CandidateScopeBar";
import type { CandidateEvaluation } from "./candidateSelection";
import styles from "./ScreenerResults.module.css";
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
  return grade === "S"
    ? "border-ink1/25 bg-subtle font-bold text-ink1"
    : "border-hairline bg-subtle/60 font-medium text-ink2";
}

const secondaryAction =
  "pgc-quiet-actions whitespace-nowrap rounded border border-hairline px-1.5 py-1 text-[11px] text-ink2 hover:border-optic/60 hover:text-optic focus-visible:text-optic";

interface ScreenerResultsTableProps {
  day: string;
  historical: boolean;
  sector?: { sector_code: string; level: string } | null;
  items: StrategyArenaPickItem[];
  selectedSyms: string[];
  inPoolSet: Set<string>;
  analyzing: boolean;
  sortCol: ScreenerSortCol | null;
  sortAsc: boolean;
  arenaQueue: QuickViewQueueContext;
  kolBadges?: Record<string, KolBatchBadgeItem>;
  evaluations: Map<string, CandidateEvaluation>;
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
  day,
  historical,
  sector,
  selectedSyms,
  inPoolSet,
  analyzing,
  sortCol,
  sortAsc,
  arenaQueue,
  kolBadges,
  evaluations,
  onToggleSort,
  onToggleSelect,
  onSelectStock,
  onOpenContextMenu,
  onOpenDualCompare,
  onOpenDrill,
  onAddBattlePlan,
}: ScreenerResultsTableProps) {
  const params = useSearchParams();
  return (
    <div className={styles.results}>
      <table className="w-full min-w-[780px] text-left text-xs">
        <thead className="bg-rail text-[11px] text-ink2">
          <tr>
            {!historical && <th className="w-8 px-2.5 py-2 text-center">选</th>}
            <th className="px-2.5 py-2 font-medium">
              <button
                type="button"
                onClick={() => onToggleSort("score")}
                className={`inline-flex items-center gap-1 transition-colors hover:text-ink1 ${
                  sortCol === "score" ? "font-bold text-optic" : ""
                }`}
              >
                标的 / 策略分
                {sortCol === "score" ? (
                  sortAsc ? (
                    <ArrowUp className="h-3 w-3" />
                  ) : (
                    <ArrowDown className="h-3 w-3" />
                  )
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
                  sortAsc ? (
                    <ArrowUp className="h-3 w-3" />
                  ) : (
                    <ArrowDown className="h-3 w-3" />
                  )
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
                  sortAsc ? (
                    <ArrowUp className="h-3 w-3" />
                  ) : (
                    <ArrowDown className="h-3 w-3" />
                  )
                ) : (
                  <ArrowUpDown className="h-3 w-3 opacity-45" />
                )}
              </button>
            </th>
            <th className="px-2.5 py-2 font-medium">策略信号与入选依据</th>
            <th className="px-2.5 py-2 text-right font-medium">操作</th>
          </tr>
        </thead>
        <tbody data-preview-list={arenaQueue.title}>
          {items.length === 0 ? (
            <tr>
              <td colSpan={6} className="py-10 text-center text-ink2">
                当日没有符合条件的标的，可切换场景或查看策略成绩单。
              </td>
            </tr>
          ) : (
            items.map((it) => {
              const evaluation = evaluations.get(it.symbol);
              const checked = selectedSyms.includes(it.symbol);
              const direction = it.pct_chg > 0 ? "text-up" : it.pct_chg < 0 ? "text-down" : "text-ink1";
              const inPool = inPoolSet.has(it.symbol);
              return (
                <tr
                  key={it.symbol}
                  data-preview-symbol={it.symbol}
                  data-stock-name={it.name}
                  data-preview-day={historical ? day : undefined}
                  onContextMenu={(e) => {
                    if (historical) return;
                    e.preventDefault();
                    onOpenContextMenu({ x: e.clientX, y: e.clientY, symbol: it.symbol, name: it.name });
                  }}
                  data-selected={checked}
                  className="pgc-quiet-row border-t border-hairline hover:bg-subtle/60 focus-within:bg-subtle/60"
                >
                  {!historical && (
                    <td className="px-2.5 py-2 text-center">
                      <input
                        type="checkbox"
                        aria-label={`选择${it.name}`}
                        checked={checked}
                        onChange={() => onToggleSelect(it.symbol)}
                        className="h-3.5 w-3.5 cursor-pointer accent-optic"
                      />
                    </td>
                  )}
                  <td className="px-2.5 py-2">
                    <div className="flex items-center gap-1.5">
                      <span
                        title="策略分，按当前场景计分"
                        className={
                          "font-mono-num tabular-nums shrink-0 rounded-[3px] border px-1.5 py-0.5 text-[11px] " +
                          gradeBadgeClass(it.grade)
                        }
                      >
                        {Number.isFinite(it.score) ? it.score.toFixed(0) + "分" : "—"}
                      </span>
                      <button
                        type="button"
                        data-preview-target
                        onClick={() => onSelectStock(it.symbol, true, arenaQueue)}
                        className="whitespace-nowrap text-[13px] font-bold text-ink1 hover:text-optic"
                      >
                        {it.name}
                      </button>
                      <span className="font-mono-num tabular-nums text-[11px] text-ink2">{it.code}</span>
                    </div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-1 text-[11px] text-ink2">
                      <span>{it.industry}</span>
                      {it.quadrant.sweet && (
                        <span className={styles.tag}><span className="text-gold">★</span>甜区</span>
                      )}
                      {it.sector_countertrend_exempt && (
                        <span
                          title="所属超级主线逆势走强，趋势轮动轨豁免短线退潮一刀切"
                          className={styles.tag}
                        >
                          逆势豁免
                        </span>
                      )}
                      {it.lhb_auth_badge && (
                        <span className={styles.tag}>
                          {it.lhb_auth_badge}
                        </span>
                      )}
                      {it.fundamental_warnings && it.fundamental_warnings.length > 0 && (
                        <span
                          title={it.fundamental_warnings.join("；")}
                          className={styles.tag}
                        >
                          <span aria-hidden className="size-[5px] rounded-full bg-gold" />基本面提示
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
                            data-preview-target
                            onClick={() => onSelectStock(it.symbol, true, arenaQueue)}
                            title={`看多${kb.bull} / 低吸${kb.pullback} / 分歧${kb.diverge} / 避险${kb.bear}`}
                            className={styles.tag + " font-mono-num tabular-nums"}
                          >
                            {isReal ? `大V·${cnt}评` : `流派·${cnt}评`}
                          </button>
                        );
                      })()}
                    </div>
                  </td>
                  <td className="font-mono-num tabular-nums px-2.5 py-2 text-right">
                    <div className={direction + " font-semibold"}>{fmtPrice(it.price)}</div>
                    <div className={direction}>{fmtPct(it.pct_chg)}</div>
                  </td>
                  <td className="font-mono-num tabular-nums px-2.5 py-2 text-right">
                    <div className="font-semibold text-ink1">
                      {Number.isFinite(it.amount_yi) ? `${it.amount_yi.toFixed(1)}亿` : "—"}
                    </div>
                    <div className="text-[11px] text-ink2">
                      {it.sector_zt_count > 0
                        ? `板块 ${it.sector_zt_count} 涨停`
                        : it.sector_zt_count === 0
                          ? "板块无涨停"
                          : "缺板块数据"}
                    </div>
                  </td>
                  <td className="px-2.5 py-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {!it.source_strategy && (
                        <span className={styles.tag}>
                          {it.signal_tag}
                        </span>
                      )}
                      {typeof it.factors?.seal_status === "string" && (
                        <span
                          className={styles.tag + " font-mono-num tabular-nums"}
                        >
                          {["高", "中"].includes(String(it.factors.break_risk)) && (
                            <span className="text-ink1">炸板风险{String(it.factors.break_risk)} ·</span>
                          )}
                          封成比{" "}
                          {typeof it.factors.fd_ratio_pct === "number" &&
                          Number.isFinite(it.factors.fd_ratio_pct)
                            ? `${it.factors.fd_ratio_pct.toFixed(1)}%`
                            : "—"}{" "}
                          · {String(it.factors.seal_status)}
                        </span>
                      )}
                      {Array.isArray(it.matched_strategies) &&
                        it.matched_strategies.map((ms) => (
                          <span
                            key={ms.strategy_id}
                            className={styles.tag}
                          >
                            {ms.short_name}
                            {ms.guard === "blocked"
                              ? "（仅观察）"
                              : ms.guard === "pause"
                                ? "（暂停核心）"
                                : ms.guard === "reduce"
                                  ? "（降权）"
                                  : ""}
                            {it.matched_strategies && it.matched_strategies.length > 1 && (
                              <span className="font-mono-num tabular-nums">
                                {" "}
                                · {Number.isFinite(ms.score) ? ms.score.toFixed(0) : "—"}
                              </span>
                            )}
                          </span>
                        ))}
                      {Number(it.factors?.sector_break_cnt ?? 0) > 0 && (
                        <span className={styles.tag + " font-mono-num tabular-nums"}>
                          板块炸{Number(it.factors?.sector_break_cnt)}家
                        </span>
                      )}
                    </div>
                    <p className="mt-1 text-xs leading-relaxed text-ink2">{it.reason_brief}</p>
                    {evaluation && <CandidateEvidence evaluation={evaluation} />}
                  </td>
                  <td className={styles.actions + " px-2.5 py-2 text-right"}>
                    {historical ? (
                      <div className="flex justify-end gap-1">
                        <Link href={replayStock(it.symbol, day)} className="desk-button text-optic">
                          当日回放
                        </Link>
                        <Link
                          className="desk-button text-optic"
                          href={
                            researchHref(
                              "screener",
                              it.symbol,
                              day,
                              [arenaQueue.title, it.signal_tag, it.reason_brief].filter(Boolean).join(" · "),
                              sector?.sector_code,
                              sector?.level,
                              params
                            ) + "&cutoff=1"
                          }
                        >
                          当日研究
                        </Link>
                      </div>
                    ) : (
                      <div className="flex items-center justify-end gap-1">
                        <button
                          type="button"
                          onClick={() => onOpenDualCompare(it.symbol)}
                          className={secondaryAction}
                        >
                          对比
                        </button>
                        <button
                          type="button"
                          onClick={() => onOpenDrill(it.symbol)}
                          className={secondaryAction}
                        >
                          练盘
                        </button>
                        <button
                          type="button"
                          data-preview-target
                          onClick={() => onSelectStock(it.symbol, true, arenaQueue)}
                          className={secondaryAction}
                        >
                          看K线
                        </button>
                        <Link
                          className={secondaryAction}
                          title={"研究" + it.name}
                          href={researchHref(
                            "screener",
                            it.symbol,
                            day,
                            [arenaQueue.title, it.signal_tag, it.reason_brief].filter(Boolean).join(" · "),
                            sector?.sector_code,
                            sector?.level,
                            params
                          )}
                        >
                          研究
                        </Link>
                        <button
                          type="button"
                          disabled={analyzing}
                          onClick={() => onAddBattlePlan([it.symbol])}
                          title={inPool ? "已在预案，点击重新评估" : "加入待买预案"}
                          className="pgc-quiet-plan whitespace-nowrap rounded px-2 py-1 text-[11px] font-medium"
                        >
                          {inPool ? "已在预案 · 重评" : "+预案"}
                        </button>
                      </div>
                    )}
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

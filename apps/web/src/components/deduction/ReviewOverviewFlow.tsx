"use client";

import { reviewMetric } from "@/lib/reviewMetric";
import Link from "next/link";
import { ArrowRight, Check, Flame, Plus, ShieldAlert, TrendingUp } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import type { HotmoneyReviewPayload } from "@/types/terminal";
import { IndustrySample } from "./IndustrySample";
import { ReviewPulse } from "./ReviewPulse";
import { ReviewDayFillsCard } from "./ReviewDayFillsCard";
import { SOPWizard } from "./SOPWizard";

function plainRoleLabel(role: string): string {
  if (role.includes("点火") || role.includes("先锋") || role.includes("龙")) return "领涨先锋";
  if (role.includes("中军") || role.includes("容量")) return "容量核心";
  if (role.includes("20cm") || role.includes("弹性")) return "20cm弹性";
  if (role.includes("补涨") || role.includes("低位")) return "补涨跟风";
  return role || "核心标的";
}

function softenJargonText(text: string): string {
  return String(text || "")
    .replaceAll("大面避雷", "亏钱风险警示")
    .replaceAll("吃大面", "大幅回撤亏损")
    .replaceAll("核按钮", "跌停重挫")
    .replaceAll("大面", "深幅回撤")
    .replaceAll("拉萨天团", "散户集中接盘");
}

interface ReviewOverviewFlowProps {
  tradeDate: string;
  panoramic: HotmoneyReviewPayload;
  sopPicks: string[];
  onSelectDate: (iso: string) => void;
  onSelectStock: (symbol: string, queue?: QuickViewQueueContext) => void;
  onAddToPlan: (symbol: string, name: string) => void;
  onJumpTheme: (themeName: string) => void;
}

/**
 * Breathable 4-Step Post-Market Review Storyline:
 *   Step 1: Today's Market Conclusion & Temperature + Clean 15D Chart
 *   Step 2: Where Money Went (Top 4 Mainlines) + Where Money Was Lost (Risk Warning Summary)
 *   Step 3: Actual fills and plan adherence
 *   Step 4: Tomorrow Playbook & Personal Plan
 */
export function ReviewOverviewFlow({
  tradeDate,
  panoramic,
  sopPicks,
  onSelectDate,
  onSelectStock,
  onAddToPlan,
  onJumpTheme,
}: ReviewOverviewFlowProps) {
  const emo = panoramic.emotion_header;
  const mainlines = (panoramic.mainline_and_height.mainlines ?? []).slice(0, 4);
  const dragons = (panoramic.mainline_and_height.height_battle.space_dragons ?? []).slice(0, 3);
  const nw = panoramic.noodle_warnings;
  const riskItems = [
    ...(nw.limit_downs_and_nukes ?? []).slice(0, 3).map((x) => ({
      symbol: x.symbol,
      name: x.name,
      tag: "跌停重挫",
      pct: x.pct_chg,
      reason: softenJargonText(x.trap_reason || x.risk_tag),
    })),
    ...(nw.broken_boards ?? []).slice(0, 2).map((x) => ({
      symbol: x.symbol,
      name: x.name,
      tag: `涨停炸板 · 回撤${x.high_drawdown_pct.toFixed(1)}%`,
      pct: x.pct_chg,
      reason: softenJargonText(x.trap_reason || x.risk_tag),
    })),
    ...(nw.deep_retrace_traps ?? []).slice(0, 2).map((x) => ({
      symbol: x.symbol,
      name: x.name,
      tag: `冲高回落 ${x.drawdown_pct.toFixed(1)}%`,
      pct: x.pct_chg,
      reason: softenJargonText(x.trap_reason),
    })),
  ].slice(0, 6);

  return (
    <div className="mx-auto w-full max-w-[1680px] space-y-3 py-2">
      <ReviewPulse day={tradeDate} header={emo} select={onSelectDate} />
      {/* STEP 2: Core Mainlines Top 4 + Risk Warning Summary */}
      <section className="grid grid-cols-1 gap-3 lg:grid-cols-12">
        {/* Left 8 cols: Top 4 Mainlines */}
        <div className="space-y-3 lg:col-span-8">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <h3 className="text-sm font-bold text-ink1">
                {!mainlines.length && panoramic.industry_sample?.length ? "行业表现" : "当日主线"}
                {mainlines.length > 0 && ` · 前 ${mainlines.length} 个方向`}
              </h3>
            </div>
            <Link
              href="/theme"
              className="inline-flex items-center gap-1 text-xs font-semibold text-optic hover:underline"
            >
              板块热力图
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>

          {!mainlines.length && panoramic.industry_sample?.length ? (
            <IndustrySample rows={panoramic.industry_sample} day={tradeDate} onSelect={onSelectStock} />
          ) : mainlines.length === 0 ? (
            <div className="pgc-surface flex flex-wrap items-center justify-between gap-3 p-5 text-xs text-ink2">
              当日没有可核对的主线记录
              <Link href={"/replay?day=" + tradeDate} className="desk-button bg-subtle">
                回看当日个股强弱 <ArrowRight size={14} />
              </Link>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2">
              {mainlines.map((ml, idx) => {
                const topRoles = (ml.roles ?? []).slice(0, 3);
                const mlQueue: QuickViewQueueContext = {
                  title: `${ml.theme_name} · 核心领涨股`,
                  items: topRoles.map((r) => ({
                    symbol: r.symbol,
                    name: r.name,
                    tag: `${plainRoleLabel(r.role)} ${fmtPct(r.pct_chg)}`,
                  })),
                };
                return (
                  <div
                    key={ml.theme_symbol || ml.theme_name}
                    className="panel-card rounded-[var(--desk-round)] flex flex-col justify-between gap-3 p-4"
                  >
                    <div className="space-y-2">
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-2">
                          <span className="font-mono-num flex h-5 w-5 shrink-0 items-center justify-center rounded-[5px] bg-subtle text-[11px] font-bold text-ink1">
                            {idx + 1}
                          </span>
                          <span className="truncate text-sm font-bold text-ink1">{ml.theme_name}</span>
                          {ml.tier_tag && (
                            <span className="shrink-0 rounded bg-up/12 px-1.5 py-0.5 text-[10px] font-semibold text-up">
                              {ml.tier_tag}
                            </span>
                          )}
                        </div>
                        <button
                          type="button"
                          onClick={() => onJumpTheme(ml.theme_name)}
                          className="shrink-0 text-[11px] font-semibold text-optic hover:underline"
                        >
                          走势资金 →
                        </button>
                      </div>

                      {/* Only 3 clean core metrics */}
                      <div className="font-mono-num flex flex-wrap items-center gap-4 text-xs">
                        <span>
                          今日{" "}
                          <b className={ml.pct_chg >= 0 ? "text-up" : "text-down"}>{fmtPct(ml.pct_chg)}</b>
                        </span>
                        {ml.trend_evidence && (
                          <span>
                            近5日{" "}
                            <b className={ml.trend_evidence.cum_5d_pct >= 0 ? "text-up" : "text-down"}>
                              {fmtPct(ml.trend_evidence.cum_5d_pct)}
                            </b>
                          </span>
                        )}
                        <span>
                          涨停 <b className="text-up">{ml.zt_count}</b> 家
                        </span>
                        <span>
                          净流{" "}
                          <b className={ml.main_net_yi >= 0 ? "text-up" : "text-down"}>
                            {ml.main_net_yi >= 0 ? "+" : ""}
                            {ml.main_net_yi.toFixed(1)}亿
                          </b>
                        </span>
                      </div>

                      {ml.catalyst_reason && (
                        <p className="line-clamp-2 text-xs leading-relaxed text-ink2">
                          驱动逻辑：{softenJargonText(ml.catalyst_reason)}
                        </p>
                      )}
                    </div>

                    {/* Top 3 Core Stocks */}
                    <div className="space-y-1.5 border-t border-hairline/70 pt-2.5">
                      {topRoles.map((st) => {
                        const inPlan = sopPicks.includes(st.symbol.toUpperCase());
                        return (
                          <div
                            key={st.symbol}
                            className="flex items-center justify-between gap-2 rounded-[var(--desk-round)] bg-subtle/50 px-2.5 py-1.5 text-xs"
                          >
                            <div className="flex min-w-0 items-center gap-1.5">
                              <button
                                type="button"
                                data-preview-symbol={st.symbol}
                                data-stock-name={st.name}
                                onClick={() => onSelectStock(st.symbol, mlQueue)}
                                className="truncate font-bold text-ink1 hover:text-optic"
                              >
                                {st.name}
                              </button>
                              <span className="shrink-0 rounded bg-panel px-1.5 py-0.5 text-[10px] text-ink2">
                                {plainRoleLabel(st.role)}
                              </span>
                              {st.boards > 0 && (
                                <span className="font-mono-num shrink-0 text-[10px] font-bold text-up">
                                  {st.boards}板
                                </span>
                              )}
                            </div>
                            <div className="flex shrink-0 items-center gap-2">
                              <span
                                className={`font-mono-num font-bold ${st.pct_chg >= 0 ? "text-up" : "text-down"}`}
                              >
                                {fmtPct(st.pct_chg)}
                              </span>
                              <button
                                type="button"
                                onClick={() => onAddToPlan(st.symbol, st.name)}
                                className={`inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[10px] font-semibold transition-colors ${
                                  inPlan
                                    ? "bg-optic/15 text-optic"
                                    : "border border-hairline bg-panel text-ink2 hover:border-optic hover:text-optic"
                                }`}
                              >
                                {inPlan ? (
                                  <Check className="h-2.5 w-2.5" />
                                ) : (
                                  <Plus className="h-2.5 w-2.5" />
                                )}
                                {inPlan ? "已加" : "计划"}
                              </button>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Right 4 cols: Risk Warnings & Highest Board Wind Vane */}
        <div className="space-y-3 lg:col-span-4">
          <div className="panel-card rounded-[var(--desk-round)] space-y-3 p-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5">
                <ShieldAlert className="h-4 w-4 text-down" />
                <h3 className="text-sm font-bold text-ink1">当日回撤与跌停</h3>
              </div>
              <span className="font-mono-num text-[11px] text-ink2">
                炸板 {reviewMetric(nw.noodle_stats.broken_count)} · 跌停{" "}
                {reviewMetric(nw.noodle_stats.dt_count)}
              </span>
            </div>

            {nw.loss_summary && (
              <p className="rounded-[var(--desk-round)] bg-down/10 px-3 py-2 text-xs leading-relaxed text-ink1">
                {softenJargonText(nw.loss_summary)}
              </p>
            )}

            <div className="space-y-2">
              {riskItems.length === 0 ? (
                <div className="py-4 text-center text-xs text-ink2">今日亏钱效应温和，无明显集中踩雷</div>
              ) : (
                riskItems.map((it) => (
                  <div
                    key={`${it.symbol}-${it.tag}`}
                    className="rounded-[var(--desk-round)] border border-hairline/70 bg-subtle/40 px-3 py-2"
                  >
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <div className="flex min-w-0 items-center gap-1.5">
                        <button
                          type="button"
                          data-preview-symbol={it.symbol}
                          data-stock-name={it.name}
                          onClick={() => onSelectStock(it.symbol)}
                          className="truncate font-bold text-ink1 hover:text-optic"
                        >
                          {it.name}
                        </button>
                        <span className="shrink-0 rounded bg-down/15 px-1.5 py-0.5 text-[10px] font-semibold text-down">
                          {it.tag}
                        </span>
                      </div>
                      <span className={`font-mono-num font-bold ${it.pct >= 0 ? "text-up" : "text-down"}`}>
                        {fmtPct(it.pct)}
                      </span>
                    </div>
                    {it.reason && <div className="mt-1 line-clamp-1 text-[11px] text-ink2">{it.reason}</div>}
                  </div>
                ))
              )}
            </div>
          </div>

          {dragons.length > 0 && (
            <div className="panel-card rounded-[var(--desk-round)] space-y-2.5 p-4">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5">
                  <Flame className="h-4 w-4 text-gold" />
                  <h3 className="text-sm font-bold text-ink1">连板高度风向标</h3>
                </div>
                <Link href="/echelon" className="text-[11px] font-semibold text-optic hover:underline">
                  完整梯队 →
                </Link>
              </div>
              <div className="space-y-1.5">
                {dragons.map((d) => (
                  <div
                    key={d.symbol}
                    className="flex items-center justify-between gap-2 rounded-[var(--desk-round)] bg-subtle/50 px-3 py-2 text-xs"
                  >
                    <div className="flex min-w-0 items-center gap-2">
                      <span className="font-mono-num rounded bg-up/15 px-1.5 py-0.5 text-[10.5px] font-bold text-up">
                        {d.boards}连板
                      </span>
                      <button
                        type="button"
                        data-preview-symbol={d.symbol}
                        data-stock-name={d.name}
                        onClick={() => onSelectStock(d.symbol)}
                        className="truncate font-bold text-ink1 hover:text-optic"
                      >
                        {d.name}
                      </button>
                    </div>
                    <span className="shrink-0 text-[11px] text-ink2">{d.seal_quality}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </section>

      <ReviewDayFillsCard tradeDate={tradeDate} />
      <section className="panel-card rounded-[var(--desk-round)] space-y-3 p-4 md:p-5">
        <div className="flex flex-wrap items-center justify-between gap-2 pb-1">
          <div className="flex items-center gap-2">
            <span className="rounded bg-gold/15 px-2 py-0.5 text-[11px] font-bold text-gold">次日计划</span>
            <h3 className="text-sm font-bold text-ink1">观察与执行清单</h3>
          </div>
          <Link
            href={"/screener?mode=auction&day=" + tradeDate}
            className="inline-flex items-center gap-1 text-xs font-semibold text-optic hover:underline"
          >
            <TrendingUp className="h-3.5 w-3.5" />
            查看当日集合竞价
          </Link>
        </div>

        <SOPWizard tradeDate={tradeDate} playScript={panoramic.play_script} />
      </section>
    </div>
  );
}

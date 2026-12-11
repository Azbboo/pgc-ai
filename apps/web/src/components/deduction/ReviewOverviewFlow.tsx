"use client";

import Link from "next/link";
import { ArrowRight, Check, Flame, Plus, ShieldAlert, TrendingUp } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import type { HotmoneyReviewPayload } from "@/types/terminal";
import { ReviewSimpleEmotionChart } from "./ReviewSimpleEmotionChart";
import { SOPWizard } from "./SOPWizard";

function plainRoleLabel(role: string): string {
  if (role.includes("点火") || role.includes("先锋") || role.includes("龙")) return "领涨先锋";
  if (role.includes("中军") || role.includes("容量")) return "容量核心";
  if (role.includes("20cm") || role.includes("弹性")) return "20cm弹性";
  if (role.includes("补涨") || role.includes("低位")) return "补涨跟风";
  return role || "核心标的";
}

function plainStageBadge(stageKey: string): string {
  if (stageKey === "climax" || stageKey === "ferment") return "border-up/45 bg-up/15 text-up";
  if (stageKey === "start") return "border-gold/45 bg-gold/15 text-gold";
  if (stageKey === "diverge") return "border-optic/45 bg-optic/15 text-optic";
  return "border-down/45 bg-down/15 text-down";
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
 *   Step 3: Tomorrow Playbook & Personal Plan (Directly on main canvas, no hidden drawer)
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
  const pm = emo.pulse_metrics;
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
      tag: `冲高回落 -${x.drawdown_pct.toFixed(1)}%`,
      pct: x.pct_chg,
      reason: softenJargonText(x.trap_reason),
    })),
  ].slice(0, 6);

  const turnoverWanYi = (pm.turnover_yi / 10000).toFixed(2);
  const turnoverDiffStr = `${pm.turnover_diff_yi >= 0 ? "+" : ""}${pm.turnover_diff_yi.toFixed(0)}亿`;

  return (
    <div className="mx-auto w-full max-w-[1360px] space-y-5 p-4 md:p-5">
      {/* STEP 1: Market Conclusion & Temperature */}
      <section className="panel-card space-y-4 p-4 md:p-5">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
          <div className="min-w-0 space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded bg-optic/15 px-2 py-0.5 text-[11px] font-bold text-optic">
                第一步 · 今日盘面定调
              </span>
              <span className={`rounded-md border px-2.5 py-0.5 text-xs font-bold ${plainStageBadge(emo.stage_key)}`}>
                {emo.stage_label}期 · {emo.temperature}°
              </span>
              {pm.feel_tag && (
                <span className="rounded bg-subtle px-2 py-0.5 text-xs font-medium text-ink1">
                  盘面体感：{softenJargonText(pm.feel_tag)}
                </span>
              )}
              {emo.inflection_tag && (
                <span className="text-xs font-semibold text-gold">{emo.inflection_tag}</span>
              )}
            </div>
            <h2 className="text-base font-bold leading-relaxed text-ink1 md:text-lg">
              {softenJargonText(emo.one_liner)}
            </h2>
            {emo.tomorrow_expectation && (
              <p className="text-xs leading-relaxed text-ink2">
                明日预期：{softenJargonText(emo.tomorrow_expectation)}
              </p>
            )}
          </div>

          <div className="shrink-0 rounded-xl border border-gold/40 bg-gold/10 px-4 py-3 text-left lg:text-right">
            <div className="text-[11px] text-ink2">明日建议总仓位上限</div>
            <div className="font-mono-num mt-0.5 text-2xl font-extrabold text-gold">
              ≤ {emo.position_cap_pct}%
            </div>
          </div>
        </div>

        {/* 4 Clean Core KPIs */}
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <div className="rounded-xl border border-hairline bg-subtle/50 px-3.5 py-2.5">
            <div className="text-[11px] text-ink2">全市场涨跌比</div>
            <div className="font-mono-num mt-1 text-sm font-bold text-ink1">
              <span className="text-up">{pm.up_count}</span> 涨 / <span className="text-down">{pm.down_count}</span> 跌
            </div>
            <div className="font-mono-num mt-0.5 text-[11px] text-ink2">红盘率 {pm.red_ratio_pct.toFixed(0)}%</div>
          </div>

          <div className="rounded-xl border border-hairline bg-subtle/50 px-3.5 py-2.5">
            <div className="text-[11px] text-ink2">两市成交额</div>
            <div className="font-mono-num mt-1 text-sm font-bold text-ink1">{turnoverWanYi} 万亿</div>
            <div className={`font-mono-num mt-0.5 text-[11px] ${pm.turnover_diff_yi >= 0 ? "text-up" : "text-down"}`}>
              较昨日 {turnoverDiffStr}
            </div>
          </div>

          <div className="rounded-xl border border-hairline bg-subtle/50 px-3.5 py-2.5">
            <div className="text-[11px] text-ink2">涨停与封板质量</div>
            <div className="font-mono-num mt-1 text-sm font-bold text-ink1">
              涨停 <span className="text-up">{pm.zt_count}</span> · 跌停 <span className="text-down">{pm.dt_count}</span>
            </div>
            <div className="font-mono-num mt-0.5 text-[11px] text-ink2">
              炸板 {pm.break_count} 家（炸板率 {pm.break_rate_pct.toFixed(0)}%）
            </div>
          </div>

          <div className="rounded-xl border border-hairline bg-subtle/50 px-3.5 py-2.5">
            <div className="text-[11px] text-ink2">连板高度与昨日涨停反馈</div>
            <div className="font-mono-num mt-1 text-sm font-bold text-ink1">
              最高 <span className="text-up">{pm.max_board}</span> 连板
            </div>
            <div className="font-mono-num mt-0.5 text-[11px] text-ink2">
              昨涨停今日均溢价{" "}
              <b className={pm.yes_zt_avg_pct >= 0 ? "text-up" : "text-down"}>{fmtPct(pm.yes_zt_avg_pct)}</b>
            </div>
          </div>
        </div>

        {/* Clean 15D Emotion Trend Chart */}
        <div className="rounded-xl border border-hairline/70 bg-subtle/30 p-3">
          <div className="mb-1.5 flex items-center justify-between text-xs">
            <span className="font-semibold text-ink1">近 15 个交易日市场情绪与涨跌停走势</span>
            <span className="text-[11px] text-ink2">点击任意柱子可切换对应日期复盘</span>
          </div>
          <ReviewSimpleEmotionChart
            cycle15d={emo.cycle_15d ?? []}
            selectedIso={tradeDate}
            onSelectDate={onSelectDate}
          />
        </div>
      </section>

      {/* STEP 2: Core Mainlines Top 4 + Risk Warning Summary */}
      <section className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        {/* Left 8 cols: Top 4 Mainlines */}
        <div className="space-y-3 xl:col-span-8">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="rounded bg-up/15 px-2 py-0.5 text-[11px] font-bold text-up">
                第二步 · 资金去了哪
              </span>
              <h3 className="text-sm font-bold text-ink1">今日核心主线 Top {mainlines.length}（精简聚焦）</h3>
            </div>
            <Link href="/theme" className="inline-flex items-center gap-1 text-xs font-semibold text-optic hover:underline">
              去题材雷达看完整走势与资金
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>

          {mainlines.length === 0 ? (
            <div className="panel-card py-10 text-center text-xs text-ink2">当日暂无显著主线聚集</div>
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
                  <div key={ml.theme_symbol || ml.theme_name} className="panel-card flex flex-col justify-between gap-3 p-4">
                    <div className="space-y-2">
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-2">
                          <span className="font-mono-num flex h-5 w-5 shrink-0 items-center justify-center rounded-md bg-subtle text-[11px] font-bold text-ink1">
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
                          今日 <b className={ml.pct_chg >= 0 ? "text-up" : "text-down"}>{fmtPct(ml.pct_chg)}</b>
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
                            className="flex items-center justify-between gap-2 rounded-lg bg-subtle/50 px-2.5 py-1.5 text-xs"
                          >
                            <div className="flex min-w-0 items-center gap-1.5">
                              <button
                                type="button"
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
                              <span className={`font-mono-num font-bold ${st.pct_chg >= 0 ? "text-up" : "text-down"}`}>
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
                                {inPlan ? <Check className="h-2.5 w-2.5" /> : <Plus className="h-2.5 w-2.5" />}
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
        <div className="space-y-4 xl:col-span-4">
          <div className="panel-card space-y-3 p-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5">
                <ShieldAlert className="h-4 w-4 text-down" />
                <h3 className="text-sm font-bold text-ink1">今日亏钱重灾区（避雷提示）</h3>
              </div>
              <span className="font-mono-num text-[11px] text-ink2">
                炸板 {nw.noodle_stats.broken_count} · 跌停 {nw.noodle_stats.dt_count}
              </span>
            </div>

            {nw.loss_summary && (
              <p className="rounded-lg bg-down/10 px-3 py-2 text-xs leading-relaxed text-ink1">
                {softenJargonText(nw.loss_summary)}
              </p>
            )}

            <div className="space-y-2">
              {riskItems.length === 0 ? (
                <div className="py-4 text-center text-xs text-ink2">今日亏钱效应温和，无明显集中踩雷</div>
              ) : (
                riskItems.map((it) => (
                  <div key={`${it.symbol}-${it.tag}`} className="rounded-lg border border-hairline/70 bg-subtle/40 px-3 py-2">
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <div className="flex min-w-0 items-center gap-1.5">
                        <button
                          type="button"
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
                    {it.reason && (
                      <div className="mt-1 line-clamp-1 text-[11px] text-ink2">{it.reason}</div>
                    )}
                  </div>
                ))
              )}
            </div>
          </div>

          {dragons.length > 0 && (
            <div className="panel-card space-y-2.5 p-4">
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
                  <div key={d.symbol} className="flex items-center justify-between gap-2 rounded-lg bg-subtle/50 px-3 py-2 text-xs">
                    <div className="flex min-w-0 items-center gap-2">
                      <span className="font-mono-num rounded bg-up/15 px-1.5 py-0.5 text-[10.5px] font-bold text-up">
                        {d.boards}连板
                      </span>
                      <button
                        type="button"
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

      {/* STEP 3: Tomorrow Playbook & Personal Plan (Directly on Main Screen!) */}
      <section className="panel-card space-y-3 p-4 md:p-5">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-3">
          <div className="flex items-center gap-2">
            <span className="rounded bg-gold/15 px-2 py-0.5 text-[11px] font-bold text-gold">
              第三步 · 明日操盘剧本与个人计划
            </span>
            <h3 className="text-sm font-bold text-ink1">复盘收口与明日执行清单</h3>
          </div>
          <Link
            href="/screener"
            className="inline-flex items-center gap-1 text-xs font-semibold text-optic hover:underline"
          >
            <TrendingUp className="h-3.5 w-3.5" />
            明早 09:25 去竞价选股看开盘表态 →
          </Link>
        </div>

        <SOPWizard tradeDate={tradeDate} playScript={panoramic.play_script} />
      </section>
    </div>
  );
}

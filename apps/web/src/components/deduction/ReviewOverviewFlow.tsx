"use client";

import { InfoTip } from "@/components/shared/InfoTip";

import { reviewMetric } from "@/lib/reviewMetric";
import Link from "next/link";
import { ArrowRight, Flame, ShieldAlert } from "lucide-react";
import { useBriefingActions, type BriefingActions } from "./briefing/BriefingStockActions";
import { validTicker } from "@/lib/routes";
import { fmtPct, safeNum } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import type { HotmoneyReviewPayload } from "@/types/terminal";
import { reviewHidden, type RiskGuardState } from "./reviewGuards";
import { IndustrySample } from "./IndustrySample";
import { DailyReviewBriefing } from "./briefing/DailyReviewBriefing";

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
  selectedDay?: string;
  changing?: boolean;
  isAdmin?: boolean;
  riskState?: RiskGuardState;
  historical: boolean;
  panoramic: HotmoneyReviewPayload;
  sopPicks: string[];
  onSelectDate: (iso: string) => void;
  onSelectStock: (symbol: string, queue?: QuickViewQueueContext) => void;
  onAddToPlan: (symbol: string, name: string) => void;
  onJumpTheme: (themeName: string) => void;
}

const head = "pgc-panel-head justify-between";
const heading = "flex items-center gap-2 text-[13px] font-semibold";
const jump = "shrink-0 text-[11px] font-semibold text-optic hover:underline";

function tone(n?: number | null) {
  return n == null || !Number.isFinite(n) || n === 0 ? "text-ink2" : n > 0 ? "text-up" : "text-down";
}

function nullablePct(n?: number | null): string {
  if (typeof n !== "number" || !Number.isFinite(n)) return "—";
  return `${n > 0 ? "+" : ""}${n.toFixed(2)}%`;
}

function nullableNet(n?: number | null): string {
  if (typeof n !== "number" || !Number.isFinite(n)) return "—";
  return `${n > 0 ? "+" : ""}${n.toFixed(1)}亿`;
}

function StockLink({ stock, onSelect, queue }: {
  stock: { name: string; symbol: string };
  onSelect: ReviewOverviewFlowProps["onSelectStock"];
  queue?: QuickViewQueueContext;
}) {
  return (
    <button data-preview-symbol={stock.symbol} data-stock-name={stock.name} title={stock.name}
      className="truncate py-1 font-semibold hover:text-optic" onClick={() => onSelect(stock.symbol, queue)}>
      {stock.name}
    </button>
  );
}

function Launch({ symbol, onTactical, pendingSymbol }: BriefingActions["tactical"] & { symbol: string }) {
  if (!onTactical || !validTicker(symbol, "CN_A")) return null;
  const busy = pendingSymbol === symbol;
  return (
    <button className={jump} title="核对当日不复权价格后推演" disabled={busy} aria-busy={busy}
      onClick={() => !reviewHidden() && onTactical(symbol)}>
      {busy ? "核对中…" : "推演"}
    </button>
  );
}

function nukeRiskTag(item: { is_limit_down?: boolean; risk_tag?: string; pct_chg: number }): string {
  if (item.is_limit_down === true || item.risk_tag === "跌停核按钮" || item.risk_tag === "跌停重挫") {
    return "跌停重挫";
  }
  if (item.risk_tag === "断板大阴警示") return "断板大阴警示";
  if (item.risk_tag === "高标断板核" || item.is_limit_down === false) return "高标断板回落";
  return item.pct_chg <= -9.5 ? "跌停重挫" : "高位回撤";
}

export function ReviewOverviewFlow({
  tradeDate,
  selectedDay,
  changing = false,
  isAdmin = false,
  riskState,
  historical,
  panoramic,
  sopPicks,
  onSelectDate,
  onSelectStock,
  onAddToPlan,
  onJumpTheme,
}: ReviewOverviewFlowProps) {
  const actions = useBriefingActions(panoramic, historical, onSelectStock, { selectedDay, changing, riskState });
  const { avoid, softWarnings, tactical } = actions;
  const riskReady = actions.riskReady !== false;
  const rawHeight = panoramic.mainline_and_height?.height_battle;
  const height = {
    space_dragons: Array.isArray(rawHeight?.space_dragons) ? rawHeight.space_dragons : [],
    yesterday_high_feedback: Array.isArray(rawHeight?.yesterday_high_feedback) ? rawHeight.yesterday_high_feedback : [],
    ladder_gaps: Array.isArray(rawHeight?.ladder_gaps) ? rawHeight.ladder_gaps : [],
    gap_alert: rawHeight?.gap_alert ?? "",
    relay_difficulty: rawHeight?.relay_difficulty ?? "",
    relay_verdict: rawHeight?.relay_verdict ?? "",
  };
  const mainlines = (Array.isArray(panoramic.mainline_and_height?.mainlines) ? panoramic.mainline_and_height.mainlines : []).slice(0, 4);
  const maxFlow = Math.max(0, ...mainlines.map((ml) => Math.abs(safeNum(ml.main_net_yi))));
  const dragons = height.space_dragons.slice(0, 3);
  const rawNw = panoramic.noodle_warnings as Partial<HotmoneyReviewPayload["noodle_warnings"]> | undefined;
  const rawStats = rawNw?.noodle_stats;
  const nw = {
    loss_summary: rawNw?.loss_summary ?? "",
    noodle_stats: {
      broken_count: rawStats?.broken_count ?? null,
      dt_count: rawStats?.dt_count ?? null,
      deep_retrace_count: rawStats?.deep_retrace_count ?? null,
      high_nuke_count: rawStats?.high_nuke_count ?? 0,
    },
    broken_boards: Array.isArray(rawNw?.broken_boards) ? rawNw.broken_boards : [],
    limit_downs_and_nukes: Array.isArray(rawNw?.limit_downs_and_nukes) ? rawNw.limit_downs_and_nukes : [],
    deep_retrace_traps: Array.isArray(rawNw?.deep_retrace_traps) ? rawNw.deep_retrace_traps : [],
  };
  const riskItems = [
    ...(nw.limit_downs_and_nukes ?? []).slice(0, 3).map((x) => ({
      symbol: x.symbol,
      name: x.name,
      tag: nukeRiskTag(x),
      pct: x.pct_chg,
      reason: softenJargonText(x.trap_reason || x.risk_tag),
    })),
    ...(nw.broken_boards ?? []).slice(0, 2).map((x) => ({
      symbol: x.symbol,
      name: x.name,
      tag: `涨停炸板 · 回撤 ${reviewMetric(Math.abs(safeNum(x.high_drawdown_pct)), 1, "%")}`,
      pct: x.pct_chg,
      reason: softenJargonText(x.trap_reason || x.risk_tag),
    })),
    ...(nw.deep_retrace_traps ?? []).slice(0, 2).map((x) => ({
      symbol: x.symbol,
      name: x.name,
      tag: `冲高回落 ${reviewMetric(Math.abs(safeNum(x.drawdown_pct)), 1, "%")}`,
      pct: x.pct_chg,
      reason: softenJargonText(x.trap_reason),
    })),
  ].slice(0, 6);

  const loss = softenJargonText(nw.loss_summary);
  const sample = !mainlines.length && !!panoramic.industry_sample?.length;

  const market = (
    <section className="grid grid-cols-1 gap-3 lg:grid-cols-12">
      <section className="panel-card flex min-w-0 flex-col overflow-hidden lg:col-span-8">
        <header className={head}>
          <h3 className={heading}>
            {sample ? "行业表现" : "当日主线"}
            {sample && <InfoTip label="行业样本口径" content="当日题材记录不足，按现行行业分类回看。仅统计至少 5 家有有效行情的行业，按等权涨幅排序。" />}
            {mainlines.length > 0 && ` · 前 ${mainlines.length} 个方向`}
          </h3>
          <Link href="/theme" className={jump}>板块热力图 →</Link>
        </header>
        {sample ? (
          <div className="p-3">
            <IndustrySample rows={panoramic.industry_sample!} day={tradeDate} onSelect={onSelectStock} />
          </div>
        ) : !mainlines.length ? (
          <div className="flex flex-wrap items-center justify-between gap-3 p-4 text-ink2">
            当日没有可核对的主线记录
            <Link href={"/theme?day=" + tradeDate} className="desk-button bg-subtle">
              查看当日市场全景 <ArrowRight size={14} />
            </Link>
          </div>
        ) : (
          <div className="grid flex-1 grid-cols-1 divide-hairline max-md:divide-y md:grid-cols-2">
            {mainlines.map((ml, idx) => {
              const leaders = (ml.roles ?? []).slice(0, 3);
              const queue: QuickViewQueueContext = {
                title: ml.theme_name + " · 核心领涨股",
                items: leaders.map((r) => ({
                  symbol: r.symbol, name: r.name, tag: plainRoleLabel(r.role) + " " + fmtPct(r.pct_chg),
                })),
              };
              const total = Math.abs(safeNum(ml.main_net_yi));
              const catalyst = softenJargonText(ml.catalyst_reason);
              const recent = ml.trend_evidence?.cum_5d_pct;
              const tenDay = ml.trend_evidence?.cum_10d_pct;
              const coverageNote = ml.trend_evidence?.coverage_note;
              const accent = idx === 0 ? "var(--up)" : idx === 1 ? "var(--gold)" : "var(--line-strong)";
              return (
                <article key={ml.theme_symbol || ml.theme_name}
                  className={"relative min-w-0 border-hairline p-3 md:odd:border-r " +
                    (mainlines.length > 2 && idx < 2 ? "md:border-b" : "")}>
                  <i aria-hidden className="absolute left-0 top-3.5 h-5 w-0.5" style={{ background: accent }} />
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-mono-num text-ink2">0{idx + 1}</span>
                    <h4 className="truncate text-sm font-bold" title={ml.theme_name}>{ml.theme_name}</h4>
                    {ml.tier_tag && <span className="truncate rounded-subtle bg-up/10 px-1.5 py-0.5 text-[10px] text-up">{ml.tier_tag}</span>}
                    {ml.mainline_continuation && (
                      <span className="inline-flex shrink-0 items-center gap-1 rounded-subtle border border-gold/45 bg-gold/10 px-1.5 py-0.5 text-[10px] font-semibold text-ink1">
                        <span className="h-1.5 w-1.5 rounded-full bg-gold" aria-hidden />
                        <span>主升延续</span>
                      </span>
                    )}
                    {ml.strength_source && (
                      <span className="shrink-0 rounded-subtle border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                        {ml.strength_source === "细分赛道" ? "高纯赛道" : ml.strength_source}
                      </span>
                    )}
                    <button className={"ml-auto " + jump} onClick={() => onJumpTheme(ml.theme_name)}>走势资金 →</button>
                  </div>
                  <div className="font-mono-num my-1.5 flex flex-wrap justify-between gap-x-2 text-[11px] text-ink2">
                    <span>今日 <b className={tone(ml.pct_chg)}>{fmtPct(ml.pct_chg)}</b></span>
                    <span>近5日 <b className={tone(recent)}>{nullablePct(recent)}</b></span>
                    {ml.trend_evidence && (
                      <span>近10日 <b className={tone(tenDay)}>{nullablePct(tenDay)}</b></span>
                    )}
                    <span>涨停 <b className="text-up">{reviewMetric(ml.zt_count)}</b></span>
                    <span>净流 <b className={tone(ml.main_net_yi)}>{nullableNet(ml.main_net_yi)}</b></span>
                  </div>
                  <div className="h-0.5 bg-subtle" aria-hidden>
                    <div className={(ml.main_net_yi ?? 0) > 0 ? "h-full bg-up" : "h-full bg-down"}
                      style={{ width: (maxFlow && ml.main_net_yi != null ? (total / maxFlow) * 100 : 0) + "%" }} />
                  </div>
                  {catalyst && <p className="my-1.5 line-clamp-1 text-[11px] text-ink2" title={catalyst}>{catalyst}</p>}
                  {coverageNote && <p className="mb-1 text-[10px] text-ink2">{coverageNote}</p>}
                  <div className="divide-y divide-hairline border-t border-hairline">
                    {leaders.map((st) => {
                      const upper = st.symbol.toUpperCase();
                      const added = sopPicks.includes(upper);
                      const softWarn = softWarnings.has(upper);
                      return (
                        <div key={st.symbol} className="flex min-h-7 items-center gap-2">
                          <StockLink stock={st} onSelect={onSelectStock} queue={queue} />
                          <span className="max-w-[25%] truncate rounded-subtle bg-subtle px-1 text-[10px] text-ink2">{plainRoleLabel(st.role)}</span>
                          {st.boards > 0 && <span className="font-mono-num shrink-0 text-[10px] text-up">{st.boards}板</span>}
                          {softWarn && (
                            <span className="shrink-0 rounded-subtle border border-gold/45 bg-gold/10 px-1 text-[10px] font-semibold text-ink1">
                              断板警示
                            </span>
                          )}
                          <b className={"font-mono-num ml-auto shrink-0 " + tone(st.pct_chg)}>{fmtPct(st.pct_chg)}</b>
                          {!actions.hidden && riskReady && !avoid.has(upper) && <>
                            <Launch symbol={st.symbol} {...tactical} />
                            <button disabled={added} onClick={() => !reviewHidden() && onAddToPlan(st.symbol, st.name)}
                              className="shrink-0 rounded-subtle border border-hairline px-1 py-0.5 text-[11px] text-ink2 enabled:hover:border-optic enabled:hover:text-optic disabled:bg-subtle">
                              {added ? "已加" : "+计划"}
                            </button>
                          </>}
                        </div>
                      );
                    })}
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      <aside className="panel-card min-w-0 overflow-hidden lg:col-span-4">
        <header className={head}>
          <h3 className={heading}><Flame className="text-gold" size={15} />连板高度风向标</h3>
          <Link href="/theme?panel=echelon" className={jump}>完整梯队 →</Link>
        </header>
        <div className="divide-y divide-hairline px-3">
          {!dragons.length && <p className="py-4 text-ink2">当日暂无连板记录</p>}
          {dragons.map((d) => (
            <div key={d.symbol} className="flex min-h-7 items-center gap-2">
              <span className="font-mono-num shrink-0 rounded-subtle bg-up/10 px-1.5 py-0.5 text-[11px] text-up">{d.boards}连板</span>
              <StockLink stock={d} onSelect={onSelectStock} />
              <span className="ml-auto truncate text-[11px] text-ink2" title={d.seal_quality}>{d.seal_quality}</span>
              {!actions.hidden && riskReady && !avoid.has(d.symbol.toUpperCase()) && <Launch symbol={d.symbol} {...tactical} />}
            </div>
          ))}
        </div>
        {!!height.ladder_gaps?.length && (
          <div className="mt-2 border-t border-hairline px-3 py-2">
            <h4 className="mb-1 font-bold">连板梯队分布</h4>
            {height.ladder_gaps.slice(0, 7).map((level) => (
              <div className="flex min-h-6 items-center gap-3 text-[11px]" key={level.boards}>
                <b className="font-mono-num w-8 shrink-0">{level.boards} 板</b>
                <span className="font-mono-num w-12 shrink-0 text-right text-ink2">{level.count} 家</span>
                <span className={level.count ? "truncate text-ink2" : "text-gold"}>{level.names.join(" · ") || "断层"}</span>
              </div>
            ))}
          </div>
        )}
        {!!height.yesterday_high_feedback?.length && (
          <div className="border-t border-hairline px-3 py-2">
            <h4 className="mb-1 font-bold">昨日连板股表现</h4>
            <p className="text-[11px] text-ink2">{height.relay_verdict}</p>
            {height.yesterday_high_feedback.slice(0, 3).map((r) => (
              <div key={r.symbol} className="flex items-center gap-2 text-[11px]">
                <StockLink stock={r} onSelect={onSelectStock} />
                <span className="text-ink2">昨 {r.pre_boards} 板</span>
                <span className="ml-auto text-ink2">{r.feedback_tag}</span>
                <b className={"font-mono-num " + tone(r.close_pct)}>{fmtPct(r.close_pct)}</b>
              </div>
            ))}
          </div>
        )}
      </aside>
    </section>
  );
  const risk = (
    <section className="panel-card min-w-0">
      <header className={head}>
        <h3 className={heading}><ShieldAlert size={15} className="text-down" />当日回撤与跌停</h3>
        <span className="font-mono-num text-[11px] text-ink2">
          炸板 {nw.noodle_stats.broken_count == null ? "—" : reviewMetric(nw.noodle_stats.broken_count)} · 跌停{" "}
          {nw.noodle_stats.dt_count == null ? "—" : reviewMetric(nw.noodle_stats.dt_count)}
        </span>
      </header>
      {loss && <p className="truncate border-l-2 border-down bg-down/5 px-3 py-1.5" title={loss}>{loss}</p>}
      <div className="divide-y divide-hairline px-3">
        {!riskItems.length && <p className="py-4 text-ink2">当日暂无可核对的回撤记录</p>}
        {riskItems.map((it) => (
          <div key={it.symbol + it.tag} className="py-0.5">
            <div className="flex items-center gap-2">
              <StockLink stock={it} onSelect={onSelectStock} />
              <span className="font-mono-num shrink-0 rounded-subtle bg-down/10 px-1.5 py-0.5 text-[10px] text-down">{it.tag}</span>
              <b className={"font-mono-num ml-auto shrink-0 " + tone(it.pct)}>{fmtPct(it.pct)}</b>
            </div>
            {it.reason && <p title={it.reason} className="truncate pb-0.5 text-[11px] text-ink2">{it.reason}</p>}
          </div>
        ))}
      </div>
    </section>
  );
  return (
    <DailyReviewBriefing
      data={panoramic}
      selectedDay={selectedDay ?? tradeDate}
      changing={changing}
      historical={historical}
      isAdmin={isAdmin}
      market={market}
      risk={risk}
      onSelectDate={onSelectDate}
      actions={actions}
    />
  );
}

"use client";

import { reviewMetric } from "@/lib/reviewMetric";
import Link from "next/link";
import { ArrowRight, Flame, ShieldAlert, TrendingUp } from "lucide-react";
import { useRankingTactical } from "@/components/workstation/useRankingTactical";
import { validTicker } from "@/lib/routes";
import { fmtPct, safeNum } from "@/lib/formatters";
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
  historical: boolean;
  panoramic: HotmoneyReviewPayload;
  sopPicks: string[];
  onSelectDate: (iso: string) => void;
  onSelectStock: (symbol: string, queue?: QuickViewQueueContext) => void;
  onAddToPlan: (symbol: string, name: string) => void;
  onJumpTheme: (themeName: string) => void;
}

const head = "flex h-9 items-center justify-between gap-2 border-b border-hairline px-3.5";
const heading = "flex items-center gap-1.5 text-sm font-bold";
const rowAction =
  "shrink-0 rounded border border-transparent px-1 py-0.5 text-[11px] text-ink2 enabled:group-hover/stock:text-optic enabled:group-focus-within/stock:text-optic enabled:hover:border-optic/50 disabled:bg-subtle";
const jump = "shrink-0 text-[11px] font-semibold text-optic hover:underline";

function tone(n?: number) {
  return !n || !Number.isFinite(n) ? "text-ink2" : n > 0 ? "text-up" : "text-down";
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

function Launch({ symbol, onTactical, pendingSymbol }: ReturnType<typeof useRankingTactical> & { symbol: string }) {
  if (!onTactical || !validTicker(symbol, "CN_A")) return null;
  const busy = pendingSymbol === symbol;
  return (
    <button className={rowAction} title="核对当日不复权价格后推演" disabled={busy} aria-busy={busy}
      onClick={() => onTactical(symbol)}>
      {busy ? "核对中…" : "推演"}
    </button>
  );
}

export function ReviewOverviewFlow({
  tradeDate,
  historical,
  panoramic,
  sopPicks,
  onSelectDate,
  onSelectStock,
  onAddToPlan,
  onJumpTheme,
}: ReviewOverviewFlowProps) {
  const tactical = useRankingTactical(tradeDate, historical, "review", "复盘推演");
  const emo = panoramic.emotion_header;
  const mainlines = (panoramic.mainline_and_height.mainlines ?? []).slice(0, 4);
  const maxFlow = Math.max(0, ...mainlines.map((ml) => Math.abs(safeNum(ml.main_net_yi))));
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

  return (
    <div className="w-full space-y-3 px-1 py-2 text-xs">
      <ReviewPulse day={tradeDate} header={emo} select={onSelectDate} />
      <section className="grid grid-cols-1 gap-3 lg:grid-cols-12">
        <section className="panel-card flex min-w-0 flex-col overflow-hidden lg:col-span-8">
          <header className={head}>
            <h3 className={heading}>
              {sample ? "行业表现" : "当日主线"}
              {mainlines.length > 0 && ` · 前 ${mainlines.length} 个方向`}
            </h3>
            <Link href="/theme" className={jump}>板块热力图 →</Link>
          </header>
          {sample ? (
            <div className="p-3">
              <IndustrySample rows={panoramic.industry_sample!} day={tradeDate} onSelect={onSelectStock} />
            </div>
          ) : !mainlines.length ? (
            <div className="flex flex-wrap items-center justify-between gap-3 p-5 text-ink2">
              当日没有可核对的主线记录
              <Link href={"/replay?day=" + tradeDate} className="desk-button bg-subtle">
                回看当日个股强弱 <ArrowRight size={14} />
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
                const accent = idx === 0 ? "var(--up)" : idx === 1 ? "var(--gold)" : "var(--line-strong)";
                return (
                  <article key={ml.theme_symbol || ml.theme_name}
                    className={"relative min-w-0 border-hairline p-3.5 md:odd:border-r " +
                      (mainlines.length > 2 && idx < 2 ? "md:border-b" : "")}>
                    <i aria-hidden className="absolute left-0 top-3.5 h-5 w-0.5" style={{ background: accent }} />
                    <div className="flex items-center gap-2">
                      <span className="font-mono-num text-ink2">0{idx + 1}</span>
                      <h4 className="truncate text-sm font-bold" title={ml.theme_name}>{ml.theme_name}</h4>
                      {ml.tier_tag && <span className="truncate rounded bg-up/10 px-1.5 py-0.5 text-[10px] text-up">{ml.tier_tag}</span>}
                      <button className={"ml-auto " + jump} onClick={() => onJumpTheme(ml.theme_name)}>走势资金 →</button>
                    </div>
                    <div className="font-mono-num my-1.5 flex flex-wrap justify-between gap-x-1 text-[11px] text-ink2">
                      <span>今日 <b className={tone(ml.pct_chg)}>{fmtPct(ml.pct_chg)}</b></span>
                      <span>近5日 <b className={tone(recent)}>{reviewMetric(recent, 2, "%", true)}</b></span>
                      <span>涨停 <b className="text-up">{reviewMetric(ml.zt_count)}</b></span>
                      <span>净流 <b className={tone(ml.main_net_yi)}>{reviewMetric(ml.main_net_yi, 1, "亿", true)}</b></span>
                    </div>
                    <div className="h-0.5 bg-subtle" aria-hidden>
                      <div className={ml.main_net_yi > 0 ? "h-full bg-up" : "h-full bg-down"}
                        style={{ width: (maxFlow ? (total / maxFlow) * 100 : 0) + "%" }} />
                    </div>
                    {catalyst && <p className="my-1.5 line-clamp-1 text-[11px] text-ink2" title={catalyst}>{catalyst}</p>}
                    <div className="divide-y divide-hairline border-t border-hairline">
                      {leaders.map((st) => {
                        const added = sopPicks.includes(st.symbol.toUpperCase());
                        return (
                          <div key={st.symbol} className="group/stock flex min-h-7 items-center gap-1.5">
                            <StockLink stock={st} onSelect={onSelectStock} queue={queue} />
                            <span className="max-w-[25%] truncate rounded bg-subtle px-1 text-[10px] text-ink2">{plainRoleLabel(st.role)}</span>
                            {st.boards > 0 && <span className="font-mono-num shrink-0 text-[10px] text-up">{st.boards}板</span>}
                            <b className={"font-mono-num ml-auto shrink-0 " + tone(st.pct_chg)}>{fmtPct(st.pct_chg)}</b>
                            <Launch symbol={st.symbol} {...tactical} />
                            <button disabled={added} onClick={() => onAddToPlan(st.symbol, st.name)}
                              className={rowAction}>
                              {added ? "已加" : "+计划"}
                            </button>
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
            <h3 className={heading}><ShieldAlert size={15} className="text-down" />当日回撤与跌停</h3>
            <span className="font-mono-num text-[11px] text-ink2">
              炸板 {reviewMetric(nw.noodle_stats.broken_count)} · 跌停 {reviewMetric(nw.noodle_stats.dt_count)}
            </span>
          </header>
          {loss && <p className="truncate border-l-2 border-down bg-down/5 px-3 py-1.5" title={loss}>{loss}</p>}
          <div className="divide-y divide-hairline px-3.5">
            {!riskItems.length && <p className="py-4 text-ink2">当日暂无可核对的回撤记录</p>}
            {riskItems.map((it) => (
              <div key={it.symbol + it.tag} className="py-0.5">
                <div className="flex items-center gap-2">
                  <StockLink stock={it} onSelect={onSelectStock} />
                  <span className="font-mono-num shrink-0 rounded bg-down/10 px-1.5 py-0.5 text-[10px] text-down">{it.tag}</span>
                  <b className={"font-mono-num ml-auto shrink-0 " + tone(it.pct)}>{fmtPct(it.pct)}</b>
                </div>
                {it.reason && <p title={it.reason} className="truncate pb-0.5 text-[11px] text-ink2">{it.reason}</p>}
              </div>
            ))}
          </div>
          <header className={head + " border-t"}>
            <h3 className={heading}><Flame className="text-gold" size={15} />连板高度风向标</h3>
            <Link href="/echelon" className={jump}>完整梯队 →</Link>
          </header>
          <div className="divide-y divide-hairline px-3.5">
            {!dragons.length && <p className="py-4 text-ink2">当日暂无连板记录</p>}
            {dragons.map((d) => (
              <div key={d.symbol} className="group/stock flex min-h-7 items-center gap-2">
                <span className="font-mono-num shrink-0 rounded bg-up/10 px-1.5 py-0.5 text-[11px] text-up">{d.boards}连板</span>
                <StockLink stock={d} onSelect={onSelectStock} />
                <span className="ml-auto truncate text-[11px] text-ink2" title={d.seal_quality}>{d.seal_quality}</span>
                <Launch symbol={d.symbol} {...tactical} />
              </div>
            ))}
          </div>
        </aside>
      </section>

      <ReviewDayFillsCard tradeDate={tradeDate} />
      <section className="panel-card min-w-0 overflow-hidden">
        <header className={head}>
          <h3 className={heading}>次日计划 · 观察与执行清单</h3>
          <Link href={"/screener?mode=auction&day=" + tradeDate} className={"flex items-center gap-1 " + jump}>
            <TrendingUp size={14} />查看当日集合竞价
          </Link>
        </header>
        <SOPWizard tradeDate={tradeDate} playScript={panoramic.play_script} />
      </section>
    </div>
  );
}

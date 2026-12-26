import { ArrowLeft, ArrowUpRight, Bell, ReceiptText } from "lucide-react";
import { useState } from "react";
import { QuickStockNotes } from "@/components/shared/QuickStockNotes";
import { cnSession } from "@/lib/domesticSession";
import { stockIntent } from "@/lib/stockIntents";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { StockIntelTab } from "@/components/workstation/StockIntelTab";
import { roundedTacticalDraft } from "@/components/workstation/tacticalModel";
import { PlanButton } from "@/components/trade/PlanDialog";
import type { Plan } from "@/components/trade/journal";
import { proposal, planTime } from "@/components/trade/planModel";
import { SelectionEvidence } from "@/components/trade/SelectionEvidence";
import { AuctionTrack, PlanChart } from "./TodayPlanCharts";
import { TodayPlanLevelEditor } from "./TodayPlanLevelEditor";
import { asPlan, code, initialLevels, number, pct, seal, tone, type Item, type Levels, type Save } from "./model";
import css from "./Plan.module.css";

const tabs = ["K 线与战术带", "09:25 竞价轨迹", "龙虎与情报", "便签与档案"];

function Archive({ row }: { row: Item }) {
  return (
    <section className={css.archive}>
      <QuickStockNotes symbol={row.symbol} name={row.name} />
      <h3>加入来源</h3>
      <div>{row.sources.map((source) => <span className={css.source} key={source}>{source}</span>)}
        <time>{row.added_at ? planTime(row.added_at) : "加入时间未记录"}</time></div>
      <p>{row.note || "暂无观察逻辑"}</p>
      <SelectionEvidence plan={asPlan(row)}/>
      {row.book?.terms.scenarios.map((s, i) => <article key={s.label}>
        <strong>{i === row.book?.terms.primary ? "跟踪中 · " : ""}{s.label}</strong>
        <p>{s.conditions.join(" · ")}</p><p>应对　{s.response}</p>
      </article>)}
      {row.book && <p>失效条件　{row.book.terms.invalidation}</p>}
    </section>
  );
}

export function TodayPlanDetailPane({
  row,
  day,
  back,
  save,
  busy,
  tab,
  setTab,
  activePlan,
  symbolPlans = [],
  onSelectPlan,
}: {
  row: Item;
  day: string;
  back: () => void;
  save: Save;
  busy: boolean;
  tab: number;
  setTab: (i: number) => void;
  activePlan?: Plan;
  symbolPlans?: Plan[];
  onSelectPlan?: (planId: string) => void;
}) {
  const effectiveRow: Item = activePlan
    ? {
        ...row,
        formal_plan_id: activePlan.id,
        low: activePlan.low ?? row.low,
        high: activePlan.high ?? row.high,
        stop: activePlan.stop ?? row.stop,
        target: activePlan.target ?? row.target,
        note: activePlan.goal || row.note,
        book: (activePlan.book ?? row.book) as Item["book"],
      }
    : row;
  const [draft, edit] = useState<Levels | null>(null);
  const values = effectiveRow.book ? initialLevels(effectiveRow) : { ...initialLevels(effectiveRow), ...draft };
  const { symbol } = effectiveRow;
  const asOfDay = day < cnSession(new Date()).day ? day : undefined;
  const store = useTerminalStore.getState;
  const plan = activePlan ?? asPlan(effectiveRow);
  const enterWatch = () => {
    const trade = store();
    if (effectiveRow.book) {
      trade.openFullWatch(symbol, {
        alertPlan: { id: effectiveRow.book.plan_id, version: effectiveRow.book.version },
      });
      return;
    }
    const levels = roundedTacticalDraft({
      low: values.low ?? undefined, high: values.high ?? undefined,
      stop: values.stop ?? undefined, target: values.target ?? undefined,
    });
    if (levels) trade.openTacticalSeed({ symbol, ...levels, sourceLabel: "今日预案" });
    else trade.openFullWatch(symbol, { layoutMode: "single" });
  };
  return (
    <section className={css.detail} aria-label="个股详情" data-active-plan-id={plan.id || undefined}>
      <div className={css.stockHead}>
        <button className={css.back} onClick={back}><ArrowLeft size={15}/>清单</button>
        <h2>{effectiveRow.name}</h2><span className="font-mono-num">{code(symbol)}</span>
        <span>{effectiveRow.industry}</span>
        <strong data-tone={tone(effectiveRow.cur_pct_chg)}>{number(effectiveRow.cur_price)}</strong>
        <b data-tone={tone(effectiveRow.cur_pct_chg)}>{pct(effectiveRow.cur_pct_chg)}</b>
        <div className={css.actions}>
          <PlanButton className={css.primary} plan={effectiveRow.book ? plan : undefined} symbol={symbol}
            initial={effectiveRow.book ? undefined : proposal(symbol, { ...plan, ...values, goal: values.note ?? "" })}>
            {effectiveRow.book ? "修改正式预案" : "升级正式预案"}
          </PlanButton>
          <button onClick={() => stockIntent("alert", symbol)}><Bell size={13}/>设提醒</button>
          <button onClick={() => {
            store().selectStock(symbol, false);
            store().recordRecentStock(symbol, effectiveRow.name);
            store().setQuickFillOpen(true);
          }}><ReceiptText size={13}/>速记成交</button>
          <button onClick={enterWatch}>全屏看盘<ArrowUpRight size={13}/></button>
        </div>
      </div>
      {symbolPlans.length > 1 && (
        <div
          role="group"
          aria-label="同股多份正式预案"
          className="flex flex-wrap items-center gap-1.5 border-b border-hairline bg-rail/50 px-3 py-1.5 text-xs"
        >
          <span className="text-ink2">同股正式预案 ({symbolPlans.length})</span>
          {symbolPlans.map((p, idx) => {
            const current = p.id === plan.id;
            return (
              <button
                key={p.id}
                type="button"
                aria-pressed={current}
                onClick={() => onSelectPlan?.(p.id)}
                className={
                  "rounded-subtle border px-2 py-0.5 text-[11px] transition-colors " +
                  (current
                    ? "border-optic/60 bg-optic/15 font-semibold text-optic"
                    : "border-hairline bg-subtle text-ink2 hover:text-ink1")
                }
              >
                {p.goal ? p.goal.slice(0, 14) : `预案 ${idx + 1}`}
              </button>
            );
          })}
        </div>
      )}
      <dl className={css.metrics}>
        <div><dt>09:25 撮合价</dt><dd>{number(effectiveRow.m_price)}</dd></div>
        <div><dt>竞价涨幅</dt><dd data-tone={tone(effectiveRow.auc_pct_chg)}>{pct(effectiveRow.auc_pct_chg)}</dd></div>
        <div><dt>竞价额（亿）</dt><dd>{number(effectiveRow.auc_amt_yi)}</dd></div>
        <div><dt>竞价量比</dt><dd>{number(effectiveRow.auc_vol_ratio)}</dd></div>
        <div><dt>封单状态</dt><dd>{seal(effectiveRow)}</dd></div>
        <div><dt>尾段特征</dt><dd data-trigger={effectiveRow.tail_hard_block ? "defense" : undefined}>{effectiveRow.tail_label || "—"}</dd></div>
        <div><dt>竞后强弱</dt><dd data-tone={tone(effectiveRow.after_auc_pct)}>{pct(effectiveRow.after_auc_pct)}</dd></div>
      </dl>
      <TodayPlanLevelEditor row={effectiveRow} activePlan={plan} draft={draft} edit={edit} save={save} busy={busy} />
      <nav aria-label="个股详情切换" className={css.tabs}>
        {tabs.map((name, i) => <button key={name} aria-pressed={tab === i} onClick={() => setTab(i)}>{name}</button>)}
      </nav>
      {tab === 0 && <PlanChart key={day + ":" + plan.id} asOfDay={asOfDay} symbol={symbol} values={values} dirty={!!draft} />}
      {tab === 1 && <AuctionTrack row={effectiveRow} day={day} />}
      {tab === 2 && <div className={css.intel}><StockIntelTab symbol={symbol}
        onAskIntelDiagnose={(question) => store().openFullWatch(symbol, { rightTab: "copilot", question })}/></div>}
      {tab === 3 && <Archive row={effectiveRow}/>}
    </section>
  );
}

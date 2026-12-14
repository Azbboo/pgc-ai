"use client";

import { useMemo } from "react";
import { ArrowUpRight, CalendarDays } from "lucide-react";
import {
  amount,
  changeTone,
  disciplineLabels,
  mistakeLabels,
  thesisLabels,
  labels,
  type Journal,
} from "./journal";
import { periodReport, periods, reportDays, windowFor, type Period } from "./periodReport";
import { planTiming } from "./growthProfile";
import { FillLesson } from "@/components/research/library/Lesson";
import { TradeReplayLink } from "./TradeReplayLink";
import { useSheetField } from "@/hooks/useSheetField";
import { GrowthReport } from "./GrowthReport";
import css from "./TradeDesk.module.css";

function Distribution<K extends string>({
  labels,
  values,
  total,
}: {
  labels: Record<K, string>;
  values: Partial<Record<K, number>>;
  total: number;
}) {
  const keys = Object.keys(labels) as K[];
  const unknown = total - keys.reduce((sum, k) => sum + (values[k] ?? 0), 0);
  return (
    <div className="space-y-1.5">
      {keys.map((k) => (
        <div key={k} className="grid grid-cols-[auto_1fr_2em] items-center gap-2">
          <span className="text-ink2">{labels[k]}</span>
          <div className="h-1.5 overflow-hidden rounded-full bg-rail">
            <div
              className="h-full rounded-full bg-optic"
              style={{ width: (total ? (100 * (values[k] ?? 0)) / total : 0) + "%" }}
            />
          </div>
          <span className="font-mono-num text-right">{values[k] ?? 0}</span>
        </div>
      ))}
      <p className="text-ink2">
        尚未评价　<span className="font-mono-num">{unknown}</span>
      </p>
    </div>
  );
}

export function TradeReport({ journal, review }: { journal: Journal; review: (seq: number) => void }) {
  const key = "trade/reports/" + journal.account + "/" + (journal.book_id || "main");
  const [profile, openProfile] = useSheetField(key + "/profile", false);
  if (journal.account !== "actual") return <PeriodicReport {...{ journal, review }} scope={key} />;
  return (
    <>
      <div className="mx-4 mb-2 mt-3 flex items-center gap-3">
        <div className={css.segments} role="group" aria-label="报告类型">
          <button aria-pressed={!profile} onClick={() => openProfile(false)}>
            周期报告
          </button>
          <button aria-pressed={profile} onClick={() => openProfile(true)}>
            能力画像
          </button>
        </div>
      </div>
      {profile ? (
        <GrowthReport {...{ journal, review }} />
      ) : (
        <PeriodicReport {...{ journal, review }} scope={key} />
      )}
    </>
  );
}

function PeriodicReport({
  journal,
  review,
  scope,
}: {
  journal: Journal;
  review: (seq: number) => void;
  scope: string;
}) {
  const [period, setPeriod] = useSheetField<Period>(scope + "/period", "month");
  const [date, choose] = useSheetField(scope + "/date", "");
  const days = useMemo(() => reportDays(journal, period), [journal, period]);
  const selected = days.includes(date) ? date : days[0];
  const r = useMemo(() => periodReport(journal, period, selected), [journal, period, selected]);
  const n = r.rows.length;
  const mistakes = (Object.keys(mistakeLabels) as (keyof typeof mistakeLabels)[]).filter(
    (k) => r.mistakes[k]
  );
  return (
    <div className={"space-y-4 p-4 leading-5" + (journal.account === "actual" ? " !pt-0" : "")}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className={css.segments}>
          {(Object.keys(periods) as Period[]).map((k) => (
            <button
              key={k}
              aria-pressed={k === period}
              onClick={() => {
                choose("");
                setPeriod(k);
              }}
            >
              {periods[k]}报
            </button>
          ))}
        </div>
        <label className="flex min-w-0 items-center gap-1 text-ink2">
          <CalendarDays size={14} />
          <select
            aria-label="报告范围"
            className="font-mono-num min-w-0 rounded-lg bg-subtle p-2 text-ink1"
            value={selected}
            onChange={(e) => choose(e.target.value)}
          >
            {days.map((day) => (
              <option key={day} value={day}>
                {day} 至 {windowFor(day, period).end}
              </option>
            ))}
          </select>
        </label>
      </div>
      <p className="text-ink2">
        {labels[journal.account]} · 截至 {r.through} ·
        仅依据当前账本与最新自评，按成交日期归集。无完整出入金记录，暂不计算收益率。
      </p>
      <dl className="grid grid-cols-2 gap-3 rounded-xl bg-subtle p-3 sm:grid-cols-4">
        <div>
          <dt className="text-ink2">已实现盈亏</dt>
          <dd className={"font-mono-num mt-1 text-[16px] " + changeTone(r.realized)}>{amount(r.realized)}</dd>
        </div>
        <div>
          <dt className="text-ink2">已记录费用</dt>
          <dd className="font-mono-num mt-1 text-[16px]">{n ? amount(r.fees) : "—"}</dd>
        </div>
        <div>
          <dt className="text-ink2">已复盘 / 成交</dt>
          <dd className="font-mono-num mt-1 text-[16px]">
            {r.checked} / {n}
          </dd>
        </div>
        <div>
          <dt className="text-ink2">核对完整 / 成交日</dt>
          <dd className="font-mono-num mt-1 text-[16px]">
            {r.covered} / {r.days}
          </dd>
        </div>
      </dl>
      {r.cash != null && (
        <p className="text-ink2">
          本期分红净额 <b className="font-mono-num text-ink1">{amount(r.cash)}</b> 元 · 含补扣，按入账日单列。
        </p>
      )}
      {!n && <p className="text-ink2">期间未记录成交。可切换到有记录的日期查看。</p>}
      {!!r.unknownFee && (
        <p className="rounded-xl bg-gold/10 px-3 py-2 text-gold">
          涉及的买卖轮次中有 {r.unknownFee} 笔费用未填，包含以前买入的持仓。相关盈亏按缺失费用为零估算。
        </p>
      )}
      {!!n && (
        <>
          <p className="text-ink2">
            本期有 {r.planned} 笔可核对事前计划，卖出 {r.sells.length} 笔，结束 {r.completed}{" "}
            轮持仓。盈亏按卖出日的逐笔金额汇总。
          </p>
          {!!(r.later + r.uncertain) && (
            <p className="text-gold">
              另有 {r.later} 笔的计划在成交后保存，{r.uncertain} 笔先后或版本待核，均不计为事前计划。
            </p>
          )}
          <div className="grid gap-4 md:grid-cols-2">
            <section>
              <h3 className="mb-2 font-semibold">研究判断 · 本人核验</h3>
              <Distribution labels={thesisLabels} values={r.thesis} total={n} />
            </section>
            <section>
              <h3 className="mb-2 font-semibold">执行纪律 · 本人核验</h3>
              <Distribution labels={disciplineLabels} values={r.discipline} total={n} />
            </section>
          </div>
          <section className="space-y-2">
            <h3 className="font-semibold">不同计划下的执行记录</h3>
            <div className={css.table}>
              <table className="whitespace-nowrap">
                <thead>
                  <tr>
                    <th>来源</th>
                    <th>成交</th>
                    <th>已核验判断</th>
                    <th>按计划</th>
                    <th>有调整</th>
                    <th>计划外</th>
                    <th>已实现</th>
                  </tr>
                </thead>
                <tbody>
                  {r.contexts.map((c) => (
                    <tr key={c.label}>
                      <td>{c.label}</td>
                      <td>{c.total}</td>
                      <td>{c.reasoned}</td>
                      <td>{c.planned}</td>
                      <td>{c.adapted}</td>
                      <td>{c.unplanned}</td>
                      <td className={changeTone(c.realized)}>{amount(c.realized)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="text-ink2">
              按每笔成交保留的版本和保存时间归类。未评价的记录不视为偏离，卖出盈亏不能单独证明某类计划有效。
            </p>
            <p className="rounded-lg bg-subtle p-3 text-ink2">
              {r.completed < 10
                ? "本期结束的持仓少于 10 轮，样本有限，只回看具体行为。"
                : "同一轮买卖可能包含多笔成交，以下按笔计数。"}
              {mistakes.length
                ? "本人标记过" +
                  mistakes.map((k) => mistakeLabels[k] + " " + r.mistakes[k] + " 笔").join("、") +
                  "。"
                : "暂未标记错题。"}
              成功案例 {r.cases.filter((f) => f.success).length} 笔。
            </p>
          </section>
          {!!r.changes.length && (
            <details className="rounded-xl bg-subtle p-3">
              <summary className="cursor-pointer">依据新信息调整的 {r.changes.length} 笔</summary>
              {r.changes.map((f) => (
                <button key={f.seq} onClick={() => review(f.seq)} className="mt-3 block text-left">
                  {f.at.replace("T", " ")} · {f.name}　{f.note || f.reason || "调整原因待补充"}{" "}
                  <ArrowUpRight size={12} className="inline" />
                </button>
              ))}
            </details>
          )}
          {!!r.cases.length && (
            <section className="space-y-2">
              <h3 className="font-semibold">案例与错题</h3>
              {r.cases.map((f) => (
                <article key={f.seq} className="space-y-1.5 rounded-xl bg-subtle p-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <b>{f.name}</b>
                    <span className="font-mono-num">{f.at.slice(0, 10)}</span>
                    {f.success && <span className="text-optic">可复用</span>}
                    {f.mistake && <span className="text-gold">{mistakeLabels[f.mistake]}</span>}
                    <button className="ml-auto text-optic" onClick={() => review(f.seq)}>
                      查看原记录
                    </button>
                    <TradeReplayLink fill={f} />
                    <FillLesson fill={f} account={journal.account} />
                  </div>
                  <p className="break-words text-ink2">
                    {planTiming(f) === "prior" ? "事前计划" : "记账时记录"}　
                    {f.plan_snapshot?.goal || f.reason || "未留下依据"}
                  </p>
                  {f.lesson && <p className="break-words">下次　{f.lesson}</p>}
                </article>
              ))}
            </section>
          )}
        </>
      )}
      {!!r.daily.length && (
        <section className="space-y-2">
          <h3 className="font-semibold">每日复盘 · {r.daily.length} 天</h3>
          {r.daily.map((d) => (
            <article key={d.day} className="space-y-1 break-words rounded-xl bg-subtle p-3">
              <p className="font-mono-num">
                {d.day}　{d.complete ? "已核对" : "待补记"}　{d.unplanned ? "有计划外决定" : "无计划外决定"}
              </p>
              {d.reason && <p>依据　{d.reason}</p>}
              {d.reflection && <p>{d.reflection}</p>}
              {d.tomorrow && <p className="text-ink2">次日关注　{d.tomorrow}</p>}
            </article>
          ))}
        </section>
      )}
    </div>
  );
}

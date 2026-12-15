"use client";

import { formatPoolPatternLabel, formatPoolText } from "@/lib/poolLabels";
import { SelectionEvidence } from "./SelectionEvidence";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import Link from "next/link";
import { useNotebook } from "@/hooks/useNotebook";
import { filterNotes, periods } from "@/components/research/notebookModel";
import { ArrowUpRight, ChevronDown, ClipboardCheck, ShieldCheck } from "lucide-react";
import {
  amount,
  changeTone,
  disciplineLabels,
  mistakeLabels,
  thesisLabels,
  type Fill,
  type Journal,
  type Stock,
} from "./journal";
import { concentration, cycleHistory, latestThesis, executionDifference } from "./reviewMetrics";
import { planTime } from "./planModel";
import { HoldingOverlap } from "./HoldingOverlap";
import { PostingLine } from "./StatementReview";
import { CitedCase } from "./CaseReference";
import { CycleView } from "./CycleTimeline";
import { ExecutionStudy } from "./ExecutionStudy";
import { TradeReplayLink } from "./TradeReplayLink";
import { planTiming } from "./growthProfile";
import css from "./TradeDesk.module.css";

function percent(n: number | null) {
  return n == null || !Number.isFinite(n) ? "—" : amount(n, false, 1) + "%";
}

export function PlanEvidence({ fill }: { fill: Fill }) {
  const snap = fill.plan_snapshot;
  if (!snap) return null;
  const difference = executionDifference(fill);
  const timing = planTiming(fill);
  return (
    <div className="space-y-1.5 rounded-lg bg-subtle px-3 py-2.5 leading-5 text-ink2">
      <div className="flex flex-wrap items-center gap-x-3">
        <b className="font-medium text-ink1">记账时计划 · {formatPoolPatternLabel(snap.source)}</b>
        {difference && <span className="font-mono-num text-optic">{difference}</span>}
      </div>
      {timing !== "prior" && (
        <p className="text-gold">
          {timing === "later"
            ? "这个版本保存于成交之后，只作事后对照。"
            : timing === "same"
              ? "计划保存与成交时间过近，不能确认先后。"
              : "缺少可核对的事前版本，只作参考。"}
        </p>
      )}
      <SelectionEvidence plan={{ ...snap, symbol: fill.symbol }} />
      {snap.goal && <p className="break-words">{formatPoolText(snap.goal)}</p>}
      {snap.version && (
        <div className="flex flex-wrap gap-x-3 text-[11px]">
          <span>
            观察{" "}
            <b className="font-mono-num">
              {amount(snap.low ?? null)}
              {snap.low !== snap.high && " – " + amount(snap.high ?? null)}
            </b>
          </span>
          <span>
            防守 <b className="font-mono-num">{amount(snap.stop ?? null)}</b>
          </span>
          <span>
            目标 <b className="font-mono-num">{amount(snap.target ?? null)}</b>
          </span>
          <span>仅作价位对照</span>
        </div>
      )}
    </div>
  );
}

type Props = { journal: Journal; watch: (s: Stock) => void; review: (seq: number) => void };

export function RiskPanel({ journal, watch, review }: Props) {
  const { positions, fills } = journal;
  const book = useNotebook();
  const { ranked, unknown, industries, share, coverage, valuation, missing } = concentration(positions);
  const params = useSearchParams();
  const [focus, setFocus] = useState(journal.account === "actual" ? params.get("focusStock") : null);
  const target = positions.find((p) => p.symbol === focus);
  const active = new Map(
    cycleHistory(fills, journal.adjustments)
      .filter((c) => c.quantity > 0)
      .map((c) => [c.symbol, c.rows])
  );
  const current = target ? [target, ...positions.filter((p) => p !== target)] : positions;
  const [mode, setMode] = useState<"stocks" | "industry">("stocks");
  if (!positions.length)
    return <p className="p-6 text-ink2">当前账户没有持仓，记账后可核对集中度和行情覆盖。</p>;
  const rows =
    mode === "stocks"
      ? (target ? [target, ...ranked.filter((p) => p !== target)] : ranked).map((p) => ({
          cost: p.cost,
          industry: p.name,
          stocks: [p],
        }))
      : industries;
  return (
    <div className="space-y-5 p-4">
      <header className="flex flex-wrap items-center gap-2">
        <ShieldCheck size={16} className="text-optic" />
        {focus ? (
          <button className="text-optic" onClick={() => setFocus(null)}>
            {target ? "已定位到 " + target.name : "原持仓有变"} · 取消定位
          </button>
        ) : (
          <h2 className="text-sm font-semibold">持仓风险</h2>
        )}
        <span className="ml-auto text-ink2">
          收盘参考　<time className="font-mono-num">{journal.as_of ?? "—"}</time>
        </span>
      </header>
      <dl className="grid grid-cols-3 gap-2 rounded-xl bg-subtle p-3 text-ink2">
        {[
          ["最大单股成本占比", percent(share(ranked[0].cost))],
          ["行情覆盖", percent(coverage)],
          ["持仓市值", amount(valuation)],
        ].map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd className="font-mono-num mt-1 break-all text-[15px] font-semibold text-ink1">{value}</dd>
          </div>
        ))}
      </dl>
      {!!missing.length && (
        <p className="break-words rounded-md bg-gold/10 p-3 leading-5 text-gold">
          {missing.map((p) => p.name).join("、")} 缺少同一交易日的有效收盘参考，暂不汇总持仓市值和浮动盈亏。
        </p>
      )}
      <HoldingOverlap journal={journal} watch={watch} />
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-semibold">持仓成本分布</h3>
          <div className={css.segments}>
            <button aria-pressed={mode === "stocks"} onClick={() => setMode("stocks")}>
              按个股
            </button>
            <button aria-pressed={mode === "industry"} onClick={() => setMode("industry")}>
              按行业与题材
            </button>
          </div>
        </div>
        {rows.map(({ industry, stocks, cost }) => (
          <div className="space-y-1" key={mode === "stocks" ? stocks[0].symbol : industry}>
            <div className="flex items-center gap-2">
              <span className="w-24 truncate" title={industry}>
                {industry}
              </span>
              <div aria-hidden className="h-2 flex-1 overflow-hidden rounded-full bg-subtle">
                <div
                  className="h-full rounded-full bg-[rgb(var(--control-rgb))]"
                  style={{ width: (share(cost) ?? 0) + "%" }}
                />
              </div>
              <span className="font-mono-num w-16 text-right">{percent(share(cost))}</span>
            </div>
            {mode === "industry" && (
              <div className="flex flex-wrap gap-x-3 text-ink2">
                {stocks.map((p) => (
                  <button onClick={() => watch(p)} key={p.symbol} className="min-h-6 hover:text-optic">
                    {p.name} ↗
                  </button>
                ))}
              </div>
            )}
          </div>
        ))}
        <p className="text-[11px] leading-5 text-ink2">
          占比和覆盖率按已录持仓成本计算，未计现金。分类取自当前股票名录，含行业或题材，{unknown}{" "}
          只分类未知，仍计入总成本。
        </p>
      </div>
      <div className="space-y-2">
        <h3 className="font-semibold">本轮持仓依据</h3>
        {current.map((c) => {
          const rows = active.get(c.symbol) ?? [];
          const first = rows[0];
          const last = rows.at(-1);
          const assessment = latestThesis(rows);
          const since = c.since?.slice(0, 10) ?? first?.at.slice(0, 10);
          const notes =
            journal.account === "actual"
              ? filterNotes(book.data?.notes ?? [], true, "all", c.symbol).filter((n) => n.tracking?.active)
              : [];
          return (
            <section
              key={c.symbol}
              className={
                "space-y-2 rounded-2xl p-3 leading-5 " + (c === target ? "bg-optic/10" : "bg-subtle")
              }
            >
              <div className="flex flex-wrap items-center gap-x-2">
                <button onClick={() => watch(last ?? c)} className="flex items-center gap-1 font-semibold">
                  {c.name}
                  <ArrowUpRight size={13} />
                </button>
                <span className={assessment?.thesis === "invalid" ? "text-gold" : "text-ink2"}>
                  {assessment?.thesis
                    ? (assessment.reviewed_at
                        ? planTime(assessment.reviewed_at)
                        : assessment.at.slice(0, 10)) +
                      " 自评 · " +
                      thesisLabels[assessment.thesis]
                    : "尚未核验"}
                </span>
                {last && (
                  <button className="ml-auto text-optic" onClick={() => review(last.seq)}>
                    复核最近一笔
                  </button>
                )}
              </div>
              <p className="break-words text-ink2">
                {!first || first.brought_forward
                  ? "期初带入，首次买入依据待核"
                  : "首次买入记录　" + (first.reason || first.plan_snapshot?.goal || "未记录依据")}
              </p>
              {first?.plan_snapshot && !first.brought_forward && planTiming(first) !== "prior" && (
                <p className="text-gold">记账时关联的版本不能确认为事前计划。</p>
              )}
              {assessment?.note && <p className="break-words">复核记录　{assessment.note}</p>}
              {journal.account === "actual" && (
                <>
                  {notes.slice(0, 2).map((n) => {
                    const t = n.tracking;
                    const asOf = t?.as_of;
                    const stale = n.last_attempt?.issue || (asOf && since && asOf < since);
                    return (
                      <details key={n.id}>
                        <summary className="cursor-pointer break-words text-optic">
                          {periods[n.horizon ?? "general"]}研究 · {n.title} ·{" "}
                          {stale ? "待更新" : t?.status === "due" ? "到期复核" : (asOf ?? "等待收盘")}
                        </summary>
                        <p className="mt-1 break-words">原判断　{n.thesis}</p>
                        {n.counter && <p className="break-words text-gold">失效条件　{n.counter}</p>}
                        {stale ? (
                          <p className="text-ink2">暂无覆盖本轮持仓的最新核验，请查看跟踪记录。</p>
                        ) : (
                          asOf && (
                            <p className="break-words text-ink2">
                              收盘核验　{asOf} · {t?.evidence}
                            </p>
                          )
                        )}
                      </details>
                    );
                  })}
                  <Link
                    className="inline-flex items-center gap-1 text-optic"
                    href={
                      "/research?tab=" +
                      (notes.length || book.isError ? "tasks" : "compose") +
                      "&symbol=" +
                      encodeURIComponent(c.symbol)
                    }
                  >
                    {book.isError
                      ? "核验暂缺，前往研究页重试"
                      : notes.length
                        ? "查看全部跟踪记录"
                        : "记录持仓判断"}
                    <ArrowUpRight size={13} />
                  </Link>
                </>
              )}
            </section>
          );
        })}
      </div>
    </div>
  );
}

export function HistoryPanel({ journal, watch, review }: Props) {
  const index = new Map(journal.fills.map((r) => [r.seq, r]));
  const cycles = cycleHistory(journal.fills, journal.adjustments);
  const params = useSearchParams();
  const [picked, setPicked] = useState(
    journal.account === "actual" ? (params.get("historyStock") ?? "") : ""
  );
  const linked = new Set(cycles.flatMap((c) => c.changes.map((a) => a.seq)));
  const separate = (journal.adjustments ?? []).filter((a) => !linked.has(a.seq));
  const choices = new Map([...cycles, ...separate].map((c) => [c.symbol, c.name]));
  const symbol = choices.has(picked) ? picked : "";
  return (
    <div className="space-y-3 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-semibold">
          <ClipboardCheck size={16} className="text-optic" />
          交易档案
        </h2>
        <select
          aria-label="筛选股票"
          className="rounded-md bg-subtle px-2 py-1.5"
          value={symbol}
          onChange={(e) => setPicked(e.target.value)}
        >
          <option value="">全部股票</option>
          {[...choices].map(([code, name]) => (
            <option key={code} value={code}>
              {name} · {code.slice(0, 6)}
            </option>
          ))}
        </select>
      </div>
      <p className="leading-5 text-ink2">
        {cycles.length
          ? "从首次买入到卖完为一轮，重新买入另起一轮。已实现盈亏按各笔显示值相加。"
          : "记录成交后可在这里回看每轮买卖和当时的依据。"}
      </p>
      {picked && !symbol && <p className="text-gold">原记录已变更，正在显示当前组合的全部档案。</p>}
      {separate.some((a) => !symbol || a.symbol === symbol) && (
        <details open={!cycles.length || !!symbol} className={css.cycle}>
          <summary>
            <b>独立账单记录</b> · 未归入买卖轮次的调整与现金收支 <ChevronDown size={15} />
          </summary>
          {separate
            .filter((a) => !symbol || a.symbol === symbol)
            .map((a) => (
              <div key={a.seq} className="mt-2 rounded-xl bg-subtle p-2">
                <PostingLine item={a} />
              </div>
            ))}
        </details>
      )}
      {cycles
        .filter((c) => !symbol || c.symbol === symbol)
        .map((c, i) => {
          const first = c.rows[0],
            last = c.rows[c.rows.length - 1];
          return (
            <details key={first.seq} open={i === 0} className={css.cycle}>
              <summary>
                <b>{c.name}</b>
                <span className="font-mono-num text-ink2">
                  {(c.changes.find((a) => a.category === "opening")?.at ?? first.at).slice(0, 10)} 至{" "}
                  {c.quantity ? "今" : last.at.slice(0, 10)}
                </span>
                <span>
                  {c.rows.length} 笔 ·{" "}
                  {c.quantity ? "持有 " + amount(c.quantity, false, 0) + " 股" : "已平仓"}
                </span>
                <span className="ml-auto text-ink2">
                  已实现　<b className={"font-mono-num " + changeTone(c.realized)}>{amount(c.realized)}</b>
                </span>
                <ChevronDown size={15} />
              </summary>
              <CycleView
                key={[journal.account, first.book_id, journal.revision, first.seq].join("/")}
                rows={c.rows}
                journal={journal}
                review={review}
              >
                {c.changes.map((item) => (
                  <div key={item.seq} className="mt-2 rounded-xl bg-subtle p-2">
                    <PostingLine item={item} />
                  </div>
                ))}
                {c.rows.map((f) => (
                  <article key={f.seq} className="space-y-2 py-3 leading-5">
                    <div className="flex flex-wrap items-center gap-x-3">
                      <time className="font-mono-num text-ink2">{f.at.replace("T", " ")}</time>
                      <b className="font-mono-num">
                        {f.side === "buy" ? "买入" : "卖出"} {amount(f.quantity, false, 0)} 股 ×{" "}
                        {amount(f.price, false, 4)}
                      </b>
                      <span className="font-mono-num text-ink2">费用 {amount(f.fee)}</span>
                    </div>
                    <PlanEvidence fill={f} />
                    {f.reason && <p className="break-words">记账时的想法　{f.reason}</p>}
                    {f.case_ref && <CitedCase fill={f} index={index} />}
                    {f.note && <p className="break-words text-ink2">事后复盘　{f.note}</p>}
                    {!!f.review_history?.length && (
                      <details className="rounded-xl bg-subtle px-3 py-2">
                        <summary className="cursor-pointer text-optic">
                          历次复核 · {f.review_history.length}
                        </summary>
                        {f.review_history
                          .slice()
                          .reverse()
                          .map((r) => (
                            <div key={r.review_seq} className="mt-2 space-y-1 break-words">
                              <p className="font-mono-num text-ink2">
                                {r.reviewed_at ? planTime(r.reviewed_at) : "时间待核"}　
                                {r.thesis && thesisLabels[r.thesis]}　
                                {r.discipline && disciplineLabels[r.discipline]}
                              </p>
                              {r.note && <p>{r.note}</p>}
                              {r.lesson && <p>下次　{r.lesson}</p>}
                              {r.case_ref && <CitedCase fill={{ ...f, ...r }} index={index} />}
                              {r.mistake && <p className="text-gold">错题　{mistakeLabels[r.mistake]}</p>}
                              {r.success && <p className="text-optic">成功案例</p>}
                            </div>
                          ))}
                      </details>
                    )}
                    {f.lesson && <p className="break-words text-ink2">下次　{f.lesson}</p>}
                    <div className="flex flex-wrap items-center gap-x-3">
                      {f.thesis && <span>{thesisLabels[f.thesis]}</span>}
                      {f.discipline && <span>{disciplineLabels[f.discipline]}</span>}
                      {f.mistake && <span className="text-gold">{mistakeLabels[f.mistake]}</span>}
                      {f.success && <span className="text-optic">可复用</span>}
                      <button className="ml-auto text-optic" onClick={() => review(f.seq)}>
                        逐笔复盘
                      </button>
                      <button className="text-optic" onClick={() => watch(f)}>
                        查看行情
                      </button>
                      <TradeReplayLink fill={f} />
                      <ExecutionStudy fill={f} journal={journal} />
                    </div>
                  </article>
                ))}
              </CycleView>
            </details>
          );
        })}
    </div>
  );
}

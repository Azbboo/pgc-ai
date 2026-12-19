"use client";

import { formatPoolPatternLabel, formatPoolText } from "@/lib/poolLabels";
import { useTerminalStore } from "@/stores/useTerminalStore";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { levelConflict } from "@/lib/researchPoolLevels";
import { SelectionEvidence } from "./SelectionEvidence";
import { ReportEvidence } from "./PlanStudies";
import { PreparationEvidence } from "./PlanComparison";
import { ClosePreparation } from "./ClosePreparation";
import { CitedCase } from "./CaseReference";
import { ReviewEditor } from "./ReviewEditor";
import { useState } from "react";
import { ArrowUpRight, BookOpenCheck, ClipboardList, NotebookPen, Plus } from "lucide-react";
import type { Fill, Journal, Plan, Save, Stock } from "./journal";
import { amount, changeTone, disciplineLabels, mistakeLabels, reviewed, thesisLabels } from "./journal";
import { PlanReminder } from "@/components/alerts/PlanReminder";
import { PlanEntries } from "./PlanEntries";
import { entryName } from "./planBindings";
import { PlanButton } from "./PlanDialog";
import { usePlans } from "./usePlans";
import { planTime, resultLabel } from "./planModel";
import { PlanEvidence } from "./TradeInsights";
import { FillLesson } from "@/components/research/library/Lesson";
import { TradeReplayLink } from "./TradeReplayLink";
import css from "./TradeDesk.module.css";

type Controls = {
  journal: Journal;
  pick: (row: Stock) => void;
  watch: (row: Stock) => void;
  selected?: string;
};
const priceOrDash = (n: number | null) => (n != null && n > 0 ? amount(n) : "—");

export function PositionsPanel({ journal, selected, pick, watch }: Controls) {
  const { positions: all, cost } = journal;
  const params = useSearchParams();
  const [focus, setFocus] = useState(journal.account === "actual" ? params.get("focusStock") : null);
  if (!all.length) return null;
  const item = focus && all.find((p) => p.symbol === focus);
  const positions = item ? [item, ...all.filter((p) => p !== item)] : all;
  return (
    <>
      <div className="flex items-center justify-between gap-2 px-4 py-3 text-ink2">
        {focus && journal.account === "actual" ? (
          <button className="text-optic" onClick={() => setFocus(null)}>
            {item ? "已定位到 " + item.name : "原持仓有变"} · 取消定位
          </button>
        ) : (
          <span>成本分布 · 已记录持仓</span>
        )}
        <span>
          收盘参考 <span className="font-mono-num">{journal.as_of ?? "—"}</span>
        </span>
      </div>
      <div
        className="mx-4 mb-3 flex h-2 gap-px overflow-hidden rounded-sm bg-subtle"
        role="group"
        aria-label="持仓成本分布"
      >
        {positions.map((p, i) => (
          <button
            key={p.symbol}
            data-preview-symbol={p.symbol}
            data-stock-name={p.name}
            className="min-w-px"
            onClick={() => pick(p)}
            title={p.name + " " + (cost > 0 ? amount((p.cost / cost) * 100, false, 1) + "%" : "—")}
            style={{ flexGrow: p.cost, background: segment(i) }}
          />
        ))}
      </div>
      <div className={css.table}>
        <table>
          <thead>
            <tr>
              <th>持仓</th>
              <th>数量 / 占比</th>
              <th>成本 / 收盘</th>
              <th>持仓成本</th>
              <th>浮动盈亏</th>
              <th>看图</th>
            </tr>
          </thead>
          <tbody>
            {positions.map((p, i) => (
              <tr key={p.symbol} aria-current={p.symbol === (selected ?? focus)}>
                <td>
                  <button
                    data-preview-symbol={p.symbol}
                    data-stock-name={p.name}
                    onClick={() => pick(p)}
                    className="text-left"
                  >
                    <span className="flex items-center gap-1.5 font-semibold">
                      <i className="h-2 w-2 rounded-sm" style={{ background: segment(i) }} />
                      {p.name}
                    </span>
                    <small>
                      {p.symbol}
                      {p.brought_forward && " · 期初带入"}
                    </small>
                    {p.factor_day && <small className="!text-gold">{p.factor_day} 复权因子变化</small>}
                  </button>
                </td>
                <td>
                  {amount(p.quantity, false, 0)}
                  <small>{cost > 0 ? amount((p.cost / cost) * 100, false, 1) + "%" : "—"}</small>
                </td>
                <td>
                  {amount(p.average, false, 4)}
                  <small>{amount(p.close)}</small>
                </td>
                <td>{amount(p.cost)}</td>
                <td className={changeTone(p.unrealized)}>
                  {amount(p.unrealized)}
                  <small>
                    {p.unrealized != null && p.cost ? amount((p.unrealized / p.cost) * 100) + "%" : "—"}
                  </small>
                </td>
                <td>
                  <button
                    className="p-1 text-ink2 hover:text-optic"
                    title={"查看" + p.name + "行情"}
                    onClick={() => watch(p)}
                  >
                    <ArrowUpRight size={15} />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="px-4 py-3 text-[11px] leading-5 text-ink2">
        按已录入数量和费用计算移动平均成本，分布仅反映持仓成本占比。成交晚于收盘快照或缺少行情时留空。
      </p>
    </>
  );
}

function segment(index: number) {
  return ["#38bdf8", "#f59e0b", "#14b8a6", "#60a5fa", "#fb7185", "#94a3b8"][index % 6];
}

export function FillsPanel({
  journal,
  records,
  pick,
  save,
  pending,
  review,
  watch,
  focus,
}: Controls & { records: Fill[]; save: Save; pending: boolean; review: boolean; focus?: number }) {
  const [open, setOpen] = useState(focus ?? 0);
  const index = new Map(records.map((r) => [r.seq, r]));
  const done = journal.fills.filter(reviewed);
  const items = [...journal.fills].reverse();
  if (!review && focus) items.sort((a, b) => Number(b.seq === focus) - Number(a.seq === focus));
  if (review)
    items.sort(
      (a, b) => Number(b.seq === focus) - Number(a.seq === focus) || Number(reviewed(a)) - Number(reviewed(b))
    );
  return (
    <>
      {review && (
        <div className="mx-3 mb-1 rounded-[var(--subtle-radius)] border border-hairline bg-subtle px-4 py-3">
          <h3 className="mb-2 flex items-center gap-1.5 text-sm font-semibold">
            <BookOpenCheck size={16} className="text-optic" />
            逐笔复盘
          </h3>
          <p className="leading-5 text-ink2">本组合全部日期，待复盘记录优先。</p>
          <div className="mt-2 flex flex-wrap gap-4 text-ink2">
            <span>
              待复盘 <b className="font-mono-num text-ink1">{items.length - done.length}</b>
            </span>
            {Object.entries(disciplineLabels).map(([key, label]) => (
              <span key={key}>
                {label}{" "}
                <b className="font-mono-num text-ink1">{done.filter((x) => x.discipline === key).length}</b>
              </span>
            ))}
          </div>
        </div>
      )}
      {items.map((fill) => (
        <article className="mx-3 my-1 rounded-[var(--subtle-radius)] border border-hairline bg-rail/40" key={fill.seq}>
          <div className="space-y-2 px-4 py-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <button
                data-preview-symbol={fill.symbol}
                data-stock-name={fill.name}
                className="font-semibold hover:text-optic"
                onClick={() => pick(fill)}
              >
                {fill.name} <span className="font-mono-num text-ink2">{fill.symbol}</span>
              </button>
              <time className="font-mono-num text-ink2">{fill.at.replace("T", " ")}</time>
              <div className="flex flex-wrap items-center gap-3">
                <button className="min-h-8 text-optic" onClick={() => watch(fill)}>
                  {journal.account === "actual" ? "图上核对" : "查看行情"}
                </button>
                <TradeReplayLink fill={fill} />
                {journal.account === "actual" && (
                  <Link
                    className="inline-flex min-h-8 items-center text-optic"
                    href={"/research?symbol=" + fill.symbol + "&decisions=1"}
                  >
                    决策记录
                  </Link>
                )}
                <button
                  className="flex min-h-8 items-center gap-1.5 text-optic"
                  onClick={() => setOpen(open === fill.seq ? 0 : fill.seq)}
                >
                  <NotebookPen size={13} />
                  {open === fill.seq ? "收起" : "复盘与更正"}
                </button>
              </div>
            </div>
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-ink2">
              <span className="font-mono-num text-ink1">
                {fill.side === "buy" ? "买入" : "卖出"} {amount(fill.quantity, false, 0)} 股 ×{" "}
                {amount(fill.price, false, 4)}
              </span>
              <span>
                费用 <b className="font-mono-num font-medium">{amount(fill.fee)}</b>
              </span>
              {fill.realized != null && (
                <span>
                  已实现{" "}
                  <b className={"font-mono-num " + changeTone(fill.realized)}>{amount(fill.realized)}</b>
                </span>
              )}
              {fill.plan && !fill.plan_snapshot && <span className="text-optic">关联预案 · 缺少原记录</span>}
            </div>
            <PlanEvidence fill={fill} />
            {fill.thesis && (
              <p className={fill.thesis === "invalid" ? "text-gold" : "text-ink2"}>
                {thesisLabels[fill.thesis]}
              </p>
            )}
            {fill.success && <p className="text-optic">成功案例 · 可复用</p>}
            {fill.reason && <p className="break-words leading-5 text-ink2">{fill.reason}</p>}
            {fill.mistake && <p className="text-gold">错题 · {mistakeLabels[fill.mistake]}</p>}
            {fill.lesson && <p className="break-words">下次　{fill.lesson}</p>}
            {open !== fill.seq && fill.case_ref && <CitedCase fill={fill} index={index} />}
            <FillLesson fill={fill} account={journal.account} />
            {(fill.note || fill.discipline) && (
              <p className="break-words rounded-[5px] bg-optic/10 p-2.5 leading-5">
                {fill.discipline && <b>{disciplineLabels[fill.discipline]}　</b>}
                {fill.note}
              </p>
            )}
          </div>
          {open === fill.seq && (
            <ReviewEditor
              index={index}
              account={journal.account}
              revision={journal.revision}
              fill={fill}
              save={save}
              pending={pending}
              close={() => setOpen(0)}
            />
          )}
        </article>
      ))}
    </>
  );
}

export function PlanList({ plans, pick, watch }: Controls & { plans: Plan[] }) {
  const params = useSearchParams();
  const [archived, setArchived] = useState(params.get("past") === "1" && params.get("tab") === "plans");
  const past = usePlans(true, archived);
  const [focus, setFocus] = useState(params.get("focusPlan"));
  const openQuickView = useTerminalStore((s) => s.openQuickView);
  const cards = archived ? (past.data ?? []) : plans;
  const exact = focus && cards.find((p) => p.id === focus || p.shared_entries?.some((e) => e.id === focus));
  const visible = exact ? [exact] : cards;
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 pt-3">
        <div className={css.segments}>
          <button aria-pressed={!archived} onClick={() => setArchived(false)}>
            跟踪中　{plans.length}
          </button>
          <button
            aria-pressed={archived}
            onClick={() => {
              setArchived(true);
              setFocus(null);
            }}
          >
            已归档
          </button>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link href="/plan" className={css.secondary}>前往今日预案作战台 ↗</Link>
          {!archived && <ClosePreparation plans={plans} />}
          <PlanButton className={css.secondary}><Plus size={14} />新建预案</PlanButton>
        </div>
      </div>
      <p className="px-4 py-2 leading-5 text-ink2">
        {archived
          ? "核对原条件后可恢复跟踪。"
          : "两账户共用预案，仅统计本账户关联此版本的成交。"}
      </p>
      {focus && (
        <div className="mx-3 flex flex-wrap items-center gap-2 rounded-[5px] bg-optic/[.07] px-3 py-2">
          {exact ? "已定位到 " + exact.name : "原预案已变动或归档"}
          <button className="ml-auto text-optic" onClick={() => setFocus(null)}>
            查看全部预案
          </button>
        </div>
      )}
      {!visible.length && (
        <div className="p-6 text-center text-ink2">
          {archived && past.isError ? (
            <button onClick={() => void past.refetch()}>读取失败，点击重试</button>
          ) : archived && past.isFetching ? (
            "读取中…"
          ) : archived ? (
            "还没有归档记录"
          ) : (
            "新建预案，写下买入条件和防守价。"
          )}
        </div>
      )}
      {visible.map((item) => {
        const linked = item.linked ?? 0;
        const book = item.book;
        const check = book?.checks[String(book.terms.primary)];
        return (
          <article
            key={item.id}
            className="mx-2 mb-1.5 space-y-2.5 rounded-[var(--subtle-radius)] border border-hairline bg-subtle/40 p-3 transition-colors hover:bg-subtle/60"
          >
            <div className="flex flex-wrap items-center gap-2">
              <button
                className="mr-auto flex items-center gap-1 font-semibold hover:text-optic"
                data-preview-symbol={item.symbol}
                data-stock-name={item.name}
                title="查看个股快览"
                onClick={() => openQuickView(item.symbol)}
              >
                {item.name}
                <span className="font-mono-num text-ink2">{item.symbol}</span>
              </button>
              <button className="desk-button" onClick={() => watch(item)}>
                看图 <ArrowUpRight size={14} />
              </button>
              <span className="text-ink2">{formatPoolPatternLabel(item.source)}</span>
              <span className="text-optic">{formatPoolPatternLabel(item.status)}</span>
              <Link
                href={"/research?symbol=" + item.symbol + "&decisions=1"}
                className="inline-flex min-h-8 items-center text-optic"
              >
                决策记录
              </Link>
            </div>
            <p className="break-words leading-5 text-ink2">{formatPoolText(item.goal)}</p>
            <SelectionEvidence plan={item} />
            {!book && levelConflict(item.low, item.high, item.stop, item.target) && (
              <p className="text-gold">
                {levelConflict(item.low, item.high, item.stop, item.target)}。制定预案前请重新核对。
              </p>
            )}
            {book && (
              <div className="space-y-1.5 rounded-[5px] bg-subtle p-3 leading-5">
                <div className="flex flex-wrap gap-x-4 text-ink2">
                  <span>
                    第 {book.generation} 条确认 · {book.terms.scenarios.length} 种情景
                  </span>
                  {item.quote && (
                    <span className="font-mono-num">
                      {item.quote.day} 收盘 {amount(item.quote.price)}
                    </span>
                  )}
                </div>
                <p className="break-words">
                  <span className="mr-2 text-gold">失效</span>
                  {book.terms.invalidation}
                </p>
                <p className="break-words">
                  <span className="mr-2 text-optic">应对</span>
                  {book.terms.scenarios[book.terms.primary].response}
                </p>
                {check && (
                  <p className="text-ink2">
                    <time className="font-mono-num">{planTime(check.checked_at)}</time>　核验 ·{" "}
                    {check.results.map((value) => resultLabel[value]).join("、")}
                  </p>
                )}
                {!!item.shared_entries?.length && (
                  <p className="text-optic">共用　{item.shared_entries.map(entryName).join("、")}</p>
                )}
                {!archived && (book.entries?.length ?? 0) > (item.shared_entries?.length ?? 0) && (
                  <p className="text-gold">部分入口已变更或移除，请重新核对。</p>
                )}
                {book.report && <ReportEvidence report={book.report} />}
                {book.preparation && <PreparationEvidence note={book.preparation} />}
                {book.origin && <span className="text-ink2">原计划　{formatPoolPatternLabel(book.origin.source)}</span>}
                {book.note && <span className="text-ink2">研究笔记　{book.note.title}</span>}
              </div>
            )}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span>
                观察{" "}
                <b className="font-mono-num text-gold">
                  {priceOrDash(item.low)}
                  {item.high !== item.low && " – " + priceOrDash(item.high)}
                </b>
              </span>
              <span>
                防守 <b className="font-mono-num">{priceOrDash(item.stop)}</b>
              </span>
              <span>
                目标 <b className="font-mono-num">{priceOrDash(item.target)}</b>
              </span>
              {!!linked && <span>已有 {linked} 笔记录</span>}
            </div>
            <div className="flex flex-wrap items-center gap-1">
              {book ? (
                <>
                  {!archived && (
                    <>
                      <PlanButton plan={item} intent="check">
                        逐项核验
                      </PlanButton>
                      <PlanReminder key={book.version} plan={item} />
                      <PlanButton plan={item}>修改预案</PlanButton>
                      <PlanEntries plan={item} />
                      <PlanButton plan={item} intent="archive" className="desk-button">
                        归档
                      </PlanButton>
                    </>
                  )}
                  <PlanButton plan={item} intent="history" className="desk-button">
                    {archived ? "历史与恢复" : "版本记录"}
                  </PlanButton>
                </>
              ) : (
                <>
                  <PlanButton plan={item}>从这里制定</PlanButton>
                  {plans.some((p) => p.book && p.symbol === item.symbol) && <PlanEntries plan={item} />}
                </>
              )}
              {!archived && (
                <button className={css.secondary + " ml-auto"} onClick={() => pick(item)}>
                  <ClipboardList size={14} />
                  记成交
                </button>
              )}
            </div>
          </article>
        );
      })}
    </>
  );
}

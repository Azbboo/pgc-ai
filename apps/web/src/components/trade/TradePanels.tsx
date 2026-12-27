"use client";

import { useSearchParams } from "next/navigation";
import { CitedCase } from "./CaseReference";
import { ReviewEditor } from "./ReviewEditor";
import { useState } from "react";
import { ArrowUpRight, BookOpenCheck, NotebookPen } from "lucide-react";
import type { Fill, Journal, Save, Stock } from "./journal";
import { amount, changeTone, disciplineLabels, mistakeLabels, reviewed, thesisLabels } from "./journal";
import { PlanEvidence } from "./TradeInsights";
import { TradeReplayLink } from "./TradeReplayLink";
import css from "./TradeDesk.module.css";

type Controls = {
  journal: Journal;
  pick: (row: Stock) => void;
  watch: (row: Stock) => void;
  selected?: string;
};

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
        className="mx-4 mb-3 flex h-2 gap-px overflow-hidden rounded-subtle bg-subtle"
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
                      <i className="h-2 w-2 rounded-subtle" style={{ background: segment(i) }} />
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
        <div className="mx-3 mb-1 rounded-subtle border border-hairline bg-subtle px-4 py-3">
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
        <article className="mx-3 my-1 rounded-subtle border border-hairline bg-rail/40" key={fill.seq}>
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
            {(fill.note || fill.discipline) && (
              <p className="break-words rounded-subtle bg-optic/10 p-2.5 leading-5">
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

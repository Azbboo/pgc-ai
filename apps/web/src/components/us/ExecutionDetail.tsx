"use client";

import { ArrowLeft, NotebookPen, Undo2 } from "lucide-react";
import { amount, changeTone } from "@/components/trade/journal";
import {
  postedResult,
  outcomes,
  resultLabels,
  scopeAttribution,
  stateLabels,
  type Draft,
  type Group,
  type Repricing,
} from "./personalExecution";
import css from "@/components/trade/TradeDesk.module.css";

const keys = [
  ["direction", "正股方向"],
  ["time", "时间"],
  ["volatility", "波动率"],
  ["fees", "费用"],
  ["residual", "未分拆差额"],
] as const;
const clock = (at: string) => at.replace("T", " ");
function Value({ n }: { n: number | null }) {
  return (
    <b className={"font-mono-num " + changeTone(n)}>
      {n != null && n > 0 ? "+" : ""}
      {amount(n)}
    </b>
  );
}

function Parts({ pnl, option }: { pnl: Repricing; option: boolean }) {
  const shown = keys.filter(([k]) => option || (k !== "volatility" && k !== "time"));
  const max = Math.max(...shown.map(([k]) => Math.abs(pnl[k] ?? 0)));
  return (
    <div className="space-y-1.5 py-2">
      {shown.map(([k, label]) => {
        const n = pnl[k];
        const width = (n == null || !max ? 0 : (Math.abs(n) * 50) / max) + "%";
        return (
          <div
            key={k}
            className="grid grid-cols-[6em_minmax(0,1fr)_minmax(6em,auto)] items-center gap-2 text-right"
          >
            <span className="text-left text-ink2">{label}</span>
            <div className="relative h-1.5 rounded-full bg-subtle">
              <span className="absolute -top-0.5 left-1/2 h-2.5 w-px bg-ink2/40" />
              {n != null && n !== 0 && (
                <span
                  className={
                    "absolute inset-y-0 rounded-full " + (n > 0 ? "left-1/2 bg-up" : "right-1/2 bg-down")
                  }
                  style={{ width }}
                />
              )}
            </div>
            <Value n={n} />
          </div>
        );
      })}
      {pnl.gap && <p className="text-gold">{pnl.gap}，未分拆部分已计入差额。</p>}
    </div>
  );
}

type Props = { group: Group; start: (draft: Draft) => void; back: () => void };
export function ExecutionDetail({ group, start, back }: Props) {
  const split = scopeAttribution(group);
  const undo = (target: number, label: string) => (
    <button
      className="inline-flex min-h-8 items-center gap-1 text-ink2 hover:text-optic"
      onClick={() => start({ kind: "void", target, label: group.symbol + " · " + label })}
    >
      <Undo2 size={13} />
      撤销{label}
    </button>
  );
  return (
    <article className="min-w-0 space-y-4 break-words rounded-[var(--desk-round)] bg-panel p-4 text-xs leading-5 md:p-5">
      <div className="flex flex-wrap items-center gap-2">
        <button className="inline-flex items-center gap-1 text-optic md:hidden" onClick={back}>
          <ArrowLeft size={14} />
          交易列表
        </button>
        <h2 className="flex min-w-0 flex-wrap items-baseline [overflow-wrap:anywhere] gap-x-2 text-[15px] font-semibold">
          <span className="font-mono-num">{group.symbol}</span>
          {group.strategy}
        </h2>
        <span className={group.state === "settlement" ? "text-gold" : "text-ink2"}>
          {stateLabels[group.state]}
        </span>
        <div className="ml-auto flex gap-2">
          <button className={css.secondary} onClick={() => start({ kind: "review", group })}>
            <NotebookPen size={13} />
            写复盘
          </button>
          {group.state !== "closed" && (
            <button className={css.primary} onClick={() => start({ kind: "close", group })}>
              平仓与结算
            </button>
          )}
        </div>
      </div>
      <section className="space-y-1 rounded-xl bg-rail p-3">
        <div className="flex flex-wrap gap-x-3 text-ink2">
          <span className="font-mono-num">美东 {clock(group.at)}</span>
          {group.spot && (
            <span>
              开仓时正股价 <span className="font-mono-num">{group.spot}</span>
            </span>
          )}
        </div>
        <p className="whitespace-pre-wrap">{group.note || "开仓时未记录判断"}</p>
        {group.event && <p className="text-optic">关联事件 · {group.event}</p>}
      </section>
      {split.rows.length > 0 && (
        <section className="space-y-2">
          <dl className="flex flex-wrap gap-x-3 gap-y-2 [&>div]:min-w-0 [&>div]:flex-auto [&_dd]:[overflow-wrap:anywhere] [&_dd]:text-sm [&_dt]:text-ink2">
            <div>
              <dt>正股已实现</dt>
              <dd>
                <Value n={split.stock} />
              </dd>
            </div>
            <div>
              <dt>期权已实现</dt>
              <dd>
                <Value n={split.options} />
              </dd>
            </div>
            <div>
              <dt>组合已实现</dt>
              <dd>
                <Value n={postedResult(group)} />
              </dd>
            </div>
          </dl>
          <p className="text-ink2">
            已扣除分摊的开仓费用和各次退出费用。分批退出按每条持仓累计到分，舍入计入差额。
            {split.gaps > 0 && <span className="text-gold">{split.gaps} 笔缺少归因数据，见各腿差额。</span>}
          </p>
        </section>
      )}
      {group.legs.map((leg) => (
        <section key={leg.leg} className="space-y-2 rounded-xl bg-subtle/70 p-3">
          <h3 className="flex flex-wrap items-center gap-x-2">
            <b>{leg.side === "long" ? "多头" : "空头"}</b>
            <span className="font-mono-num break-all">{leg.occ || "正股"}</span>
            {leg.expiration && (
              <span className="font-mono-num text-ink2">
                {leg.expiration} 到期 · 乘数 {leg.multiplier}
              </span>
            )}
            <span className={"ml-auto " + (leg.state === "settlement" ? "text-gold" : "text-ink2")}>
              {stateLabels[leg.state]}
            </span>
          </h3>
          <div className="font-mono-num flex flex-wrap gap-x-3 text-ink2">
            <span>
              开仓 {leg.quantity}
              {leg.occ ? " 张" : " 股"} × {leg.price}
            </span>
            <span>费用 {leg.fee}</span>
            {leg.iv_pct && <span>隐含波动率 {leg.iv_pct}%</span>}
            <span>剩余 {leg.remaining}</span>
          </div>
          {leg.mark && (
            <div>
              {leg.mark.reason ? (
                <span className="text-gold">{leg.mark.reason}</span>
              ) : (
                <>
                  <span className="font-mono-num">
                    {leg.mark.delayed ? "延迟 · " : ""}
                    {leg.mark.method} {leg.mark.price} · {clock(leg.mark.stamp ?? "")}
                  </span>
                  <span className="ml-3">
                    浮动 <Value n={leg.unrealized} />
                  </span>
                </>
              )}
            </div>
          )}
          {leg.exits.map((exit) => (
            <details key={exit.seq} className="rounded-lg bg-panel px-3 py-2" open>
              <summary className="cursor-pointer">
                <span className="font-mono-num">
                  {clock(exit.at)} · {outcomes[exit.outcome]} {exit.quantity} × {exit.price}
                </span>{" "}
                · <Value n={exit.pnl.net} />
              </summary>
              <p className="font-mono-num mt-1 text-ink2">
                退出费用 {exit.fee}
                {exit.spot && " · 正股价 " + exit.spot}
                {exit.iv_pct && " · 隐含波动率 " + exit.iv_pct + "%"}
              </p>
              <Parts pnl={exit.pnl} option={!!leg.occ} />
              {exit.note && <p className="whitespace-pre-wrap">{exit.note}</p>}
              {undo(
                exit.seq,
                "本次退出" + (split.rows.filter((r) => r.seq === exit.seq).length > 1 ? "（含同次各腿）" : "")
              )}
            </details>
          ))}
        </section>
      ))}
      {group.legs.some((l) => l.occ && l.exits.length > 0) && (
        <details className="text-ink2">
          <summary className="cursor-pointer text-optic">归因口径与局限</summary>
          按实际成交计算损益。标准合约用欧式模型依次替换正股价格、剩余时间和隐含波动率，按美东到期日常规收盘时刻计到期，年按
          365
          天，利率与股息率均假设为零。分拆顺序会影响各项贡献，差额包含模型偏差、价差和舍入。事件影响由本人核验，未重复计入金额。
        </details>
      )}
      {[...group.reviews].reverse().map((r) => (
        <section className="space-y-1 rounded-xl bg-optic/5 p-3" key={r.seq}>
          <h3 className="font-medium">复盘 · {resultLabels[r.result]}</h3>
          {r.event_impact && <p className="whitespace-pre-wrap text-optic">事件影响 · {r.event_impact}</p>}
          <p className="whitespace-pre-wrap">{r.note}</p>
          {undo(r.seq, "本次复盘")}
        </section>
      ))}
      {!split.rows.length && !group.reviews.length && undo(group.group, "整组开仓")}
    </article>
  );
}

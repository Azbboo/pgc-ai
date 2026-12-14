"use client";

import {
  ArrowUpRight,
  BookmarkCheck,
  ChevronRight,
  ClipboardPenLine,
  NotebookPen,
  PencilLine,
  Plus,
  Waypoints,
} from "lucide-react";
import Link from "next/link";
import { useId } from "react";
import { useScrollPlace } from "@/hooks/useScrollPlace";
import { amount, changeTone, reviewed, type Journal, type Plan, type TradeTab } from "./journal";
import { PlanButton } from "./PlanDialog";
import styles from "./JournalGlance.module.css";

export function JournalTotals({ data }: { data: Journal }) {
  if (!data.positions.length && !data.fills.length) return null;
  const sold = data.fills.some((f) => f.side === "sell" && f.realized != null);
  const items = [
    ["当前持仓成本", data.cost],
    ["浮动盈亏", data.positions.length ? data.unrealized : null],
    ["累计已实现", sold ? data.realized : null],
  ] as const;
  return (
    <div className={styles.totals}>
      <dl>
        {items.map(([label, raw], i) => {
          const value = Number.isFinite(raw) ? raw : null;
          const full = amount(value);
          return (
            <div key={label}>
              <dt>{label}</dt>
              <dd
                className={"font-mono-num " + (i ? changeTone(value) : "")}
                data-long={full.length > 10}
                title={value == null ? "暂无对应记录" : full + " 元"}
              >
                {full}
              </dd>
            </div>
          );
        })}
      </dl>
      {!!data.positions.length && (
        <p>
          {data.as_of ? (
            <>
              浮动盈亏按 <time className="font-mono-num">{data.as_of}</time> 收盘参考价核对
            </>
          ) : (
            "缺少有效收盘参考价"
          )}
          {!Number.isFinite(data.unrealized) ? "，部分持仓待核。" : "。"}
          {!sold && "当前组合尚未记录卖出。"}
        </p>
      )}
      {data.positions.some((p) => p.factor_day) && (
        <p>持有期间复权因子有变化。盈亏按已录股数和成本计算，请在持仓中核对送转和分红。</p>
      )}
      {Number.isFinite(data.fees_missing) && data.fees_missing > 0 && (
        <p><span className="font-mono-num">{data.fees_missing}</span> 笔费用未填，相关盈亏按费用为零估算。</p>
      )}
    </div>
  );
}

type RailProps = {
  data: Journal;
  plans: Plan[];
  active: string;
  pick: (plan: Plan) => void;
  open: (tab: TradeTab, focus?: number) => void;
};

export function JournalRail({ data, plans, active, pick, open }: RailProps) {
  const { element } = useScrollPlace<HTMLElement>(
    "trade/plans/" + data.account + "/" + (data.book_id || "main")
  );
  const total = data.fills.length;
  const pending = data.fills.filter((item) => !reviewed(item)).reverse();
  const done = total - pending.length;
  const mistakes = data.fills.filter((item) => item.mistake);
  return (
    <aside className={styles.rail} ref={element}>
      <div className={styles.plans}>
        <div className={styles.group}>
          <button onClick={() => open("plans")}>
            <Waypoints size={16} />
            研究计划 <span>{plans.length}</span>
          </button>
          <PlanButton className={styles.add}>
            <Plus size={15} />
            <span className="sr-only">新建交易计划</span>
          </PlanButton>
        </div>
        {plans.map((plan) => (
          <button
            key={plan.id}
            data-preview-symbol={plan.symbol}
            data-stock-name={plan.name}
            className={styles.plan}
            aria-current={plan.id === active}
            onClick={() => pick(plan)}
          >
            <span>
              <b>{plan.name}</b>
              <em>{plan.status}</em>
            </span>
            <span>
              <small className="font-mono-num">{plan.symbol}</small>
              {plan.source}
            </span>
            {plan.goal && (
              <span className="truncate" title={plan.goal}>
                {plan.goal}
              </span>
            )}
          </button>
        ))}
        {!plans.length && (
          <div className={styles.planHelp}>
            <p>记下观察区间和离场条件，录入成交时就能对照原计划。</p>
            <div className="flex flex-wrap items-center gap-3">
              <PlanButton className={styles.create}>
                <PencilLine size={13} />
                制定预案
              </PlanButton>
              <Link href="/screener">
                去选股 <ArrowUpRight size={13} />
              </Link>
            </div>
          </div>
        )}
      </div>
      <section className={styles.review}>
        <div className={styles.group}>
          <button onClick={() => open("review")}>
            <ClipboardPenLine size={16} />
            待复盘 <span>{pending.length}</span>
          </button>
          {total > 0 && (
            <span className="text-ink2">
              已复盘{" "}
              <b className="font-mono-num">
                {done}/{total}
              </b>
            </span>
          )}
        </div>
        {total > 0 && <progress max={total} value={done} aria-label="已复盘成交" />}
        {pending.slice(0, 5).map((f) => (
          <button
            key={f.seq}
            className={styles.pending}
            data-preview-symbol={f.symbol}
            data-stock-name={f.name}
            onClick={() => open("review", f.seq)}
          >
            <time className="font-mono-num">{f.at.slice(5, 10)}</time>
            <b>{f.name}</b>
            <span>{f.side === "buy" ? "买入" : "卖出"}</span>
            <ChevronRight size={13} />
          </button>
        ))}
        {!pending.length && <p>{total ? "当前账本的逐笔复盘已完成。" : "暂无待复盘记录"}</p>}
        <button className={styles.action} onClick={() => open("review")}>
          三分钟复盘 <ArrowUpRight size={15} />
        </button>
        <div className={styles.library}>
          <button onClick={() => open("mistakes")}>
            <NotebookPen size={14} />
            交易错题 <span>{mistakes.length}</span>
          </button>
          <button onClick={() => open("success")}>
            <BookmarkCheck size={14} />
            成功案例 <span>{data.fills.filter((f) => f.success).length}</span>
          </button>
        </div>
      </section>
    </aside>
  );
}

function LedgerArt() {
  const id = useId();
  return (
    <svg aria-hidden="true" viewBox="0 0 190 112" width="190" height="112" className={styles.art}>
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="1" y2=".95">
          <stop stopColor="var(--brand-start)" />
          <stop offset=".55" stopColor="var(--brand-mid)" />
          <stop offset="1" stopColor="var(--brand-end)" />
        </linearGradient>
      </defs>
      <g
        fill="none"
        stroke={"url(#" + id + ")"}
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <ellipse
          opacity=".28"
          cx="95"
          cy="82"
          rx="75"
          ry="20"
          transform="rotate(-7 95 82)"
          strokeDasharray="2 6"
        />
        <g transform="rotate(-10 95 60)">
          <rect x="56" y="17" width="64" height="75" rx="10" fill="var(--bg-panel)" />
          <rect x="56" y="17" width="64" height="75" rx="10" fill={"url(#" + id + ")"} opacity=".17" />
          <rect x="63" y="21" width="62" height="75" rx="9" fill="var(--bg-subtle)" />
          <path d="M75 21v75M85 41h27M85 51h20M85 61h17M85 71h8" />
          <path
            d="m108 72 28-30 8 8-28 30-11 3zM131 47l8 8M108 72l8 8"
            fill="var(--bg-panel)"
            strokeWidth="2.3"
          />
        </g>
        <path d="M40 53v10m-5-5h10M143 21v14m-7-7h14M153 67v6m-3-3h6" opacity=".85" />
      </g>
    </svg>
  );
}

export function EmptyJournal({
  data,
  tab,
  record,
  history,
}: {
  data: Journal;
  tab: TradeTab;
  record: () => void;
  history: () => void;
}) {
  const closed = data.fills.length > 0;
  return (
    <div className={styles.empty}>
      <LedgerArt />
      <h2>{closed ? "当前没有持仓" : tab === "positions" ? "暂无已记录持仓" : "暂时没有成交记录"}</h2>
      <p>
        {closed
          ? "已平仓的交易仍可在档案中查看，从第一笔买入回顾到最后一次卖出。"
          : data.account === "paper"
            ? "在模拟组合里记下假设买卖，单独追踪研究结果。"
            : "手动记录或导入已发生的成交，查看持仓成本和逐笔盈亏。研究计划不会生成持仓。"}
      </p>
      <div className={styles.links}>
        {closed && (
          <button onClick={history}>
            查看交易档案 <ChevronRight size={14} />
          </button>
        )}
        <button onClick={record}>
          <Plus size={15} />
          {closed ? "再记一笔" : "开始记账"}
        </button>
      </div>
    </div>
  );
}

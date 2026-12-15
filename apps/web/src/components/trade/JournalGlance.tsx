"use client";

import { ArrowRight, Rows3 } from "lucide-react";
import Link from "next/link";
import { amount, changeTone, type Journal, type TradeTab } from "./journal";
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
              浮动盈亏按 <time className="font-mono-num">{data.as_of}</time> 收盘参考价计算
            </>
          ) : (
            "缺少有效收盘参考价"
          )}
          {!Number.isFinite(data.unrealized) ? "，部分持仓待核。" : "。"}
          {!sold && "尚无卖出记录。"}
        </p>
      )}
      {data.positions.some((p) => p.factor_day) && (
        <p>持有期间复权因子有变，盈亏按已录股数和成本计算，请核对送转和分红。</p>
      )}
      {Number.isFinite(data.fees_missing) && data.fees_missing > 0 && (
        <p><span className="font-mono-num">{data.fees_missing}</span> 笔费用未填，相关盈亏按费用为零估算。</p>
      )}
    </div>
  );
}

export function EmptyJournal({
  data, tab, composerOpen, record, history,
}: {
  data: Journal;
  tab: TradeTab;
  composerOpen: boolean;
  record: () => void;
  history: () => void;
}) {
  const closed = data.fills.length > 0;
  return (
    <div className={styles.empty}>
      <span aria-hidden className={styles.mark}><Rows3 size={28} strokeWidth={1} /></span>
      <h2>{closed ? "当前已空仓" : tab === "positions" ? "暂无持仓记录" : "暂无成交记录"}</h2>
      <p>
        {closed ? "已平仓的交易可在历史档案中回看。"
          : data.account === "paper" ? "记下模拟买卖，单独跟踪盈亏。"
          : "记入或导入成交，查看持仓成本与盈亏。"}
      </p>
      <div className={styles.links}>
        {!composerOpen && <button onClick={record}>聚焦记一笔</button>}
        {closed && <button onClick={history}>查看历史档案</button>}
        <Link href="/screener?mode=radar">去选股建预案 <ArrowRight size={13} /></Link>
      </div>
    </div>
  );
}

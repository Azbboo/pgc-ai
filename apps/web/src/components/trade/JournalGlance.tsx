"use client";

import { InfoTip } from "@/components/shared/InfoTip";
import { PrecisionNumber } from "@/components/ui/PrecisionNumber";
import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { amount, changeTone, type Journal, type TradeTab } from "./journal";
import styles from "./JournalGlance.module.css";

export function JournalTotals({ data }: { data: Journal }) {
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const owner = useAuthStore((s) => s.authUser?.user_id ?? "guest");
  if (!data.positions.length && !data.fills.length) return null;
  const sold = data.fills.some((f) => f.side === "sell" && f.realized != null);
  const incomplete = data.positions.length > 0 && !Number.isFinite(data.unrealized);
  const contextKey = `${owner}|${data.account}|${data.book_id ?? "main"}`;
  const notes = [
    data.positions.length > 0 && (data.as_of
      ? `浮动盈亏按 ${data.as_of} 收盘参考价计算。`
      : "缺少有效收盘参考价。"),
    !sold && "尚无卖出记录。",
    data.positions.some((p) => p.factor_day) &&
      "持有期间复权因子有变，盈亏按已录股数和成本计算，请核对送转和分红。",
    Number.isFinite(data.fees_missing) && data.fees_missing > 0 &&
      `${data.fees_missing} 笔费用未填，相关盈亏按费用为零估算。`,
  ].filter(Boolean);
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
          const full = hidden ? "••••" : amount(value);
          return (
            <div key={label}>
              <dt>
                {label}
                {i === 1 && incomplete && <span className="text-gold">部分持仓待核</span>}
                {i === 0 && notes.length > 0 && (
                  <InfoTip label="账本统计口径" content={notes.join("\n")} />
                )}
              </dt>
              <dd
                className={"font-mono-num " + (i && !hidden ? changeTone(value) : "")}
                data-long={!hidden && full.length > 10}
                title={hidden ? undefined : value == null ? "暂无对应记录" : full + " 元"}
              >
                <PrecisionNumber
                  value={value}
                  mode="amount"
                  digits={2}
                  masked={hidden}
                  contextKey={`${contextKey}:${label}`}
                />
              </dd>
            </div>
          );
        })}
      </dl>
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
      <h2>{closed ? "当前已空仓" : tab === "positions" ? "暂无持仓记录" : "暂无成交记录"}</h2>
      <div className={styles.links}>
        {!composerOpen && <button onClick={record}>聚焦记一笔</button>}
        {closed && <button onClick={history}>查看历史档案</button>}
        <Link href="/screener?mode=radar">去选股建预案 <ArrowRight size={13} /></Link>
      </div>
    </div>
  );
}

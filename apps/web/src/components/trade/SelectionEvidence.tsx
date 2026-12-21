import Link from "next/link";
import { ArrowUpRight, ChevronRight } from "lucide-react";
import { selectionHref } from "@/lib/decisionSource";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { roleLabel, tone } from "../theme/themeDiscovery";
import type { Plan } from "./journal";

const names = { theme: "板块研究", screener: "选股雷达", today: "今日总览", research: "个股研究" };

export function SelectionEvidence({ plan }: { plan: Pick<Plan, "symbol" | "book" | "selection"> }) {
  const choice = plan.selection ?? plan.book?.origin?.selection;
  if (!choice) return null;
  const peers = choice.peers ?? [];
  const focus = peers.find((row) => row.symbol === plan.symbol);
  const date = choice.analysis_day;
  const count = peers.length;
  return (
    <details className="group rounded-subtle bg-optic/[0.065] px-3 leading-5">
      <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-2 py-2.5">
        <ChevronRight size={13} className="text-optic transition-transform group-open:rotate-90" />
        <span className="font-medium text-optic">入选依据</span>
        <time className="font-mono-num text-ink2">{choice.day}</time>
        <span className="min-w-0 break-all">{choice.sector_name || names[choice.source]}</span>
        {focus && <span className="text-ink2">{roleLabel(focus.role_tag)}</span>}
        {count > 1 && <span className="ml-auto text-optic">{count} 股对比</span>}
      </summary>
      <div className="space-y-2 pb-2.5">
        {choice.partial && <p className="text-gold">入选时尚未确认收盘。</p>}
        {choice.basis && <p className="break-words">{choice.basis}</p>}
        {choice.reason && <p className="break-words">带入备注　{choice.reason}</p>}
        {choice.close != null && (
          <p>
            当日记录价　<span className="font-mono-num">{fmtPrice(choice.close)}</span>
          </p>
        )}
        {!!peers.length && (
          <div className="grid gap-1" aria-label="入选时的对比">
            {peers.map((row) => (
              <div
                key={row.symbol}
                className={
                  "flex flex-wrap items-center gap-x-2 rounded-subtle px-2 py-1.5 " +
                  (row === focus ? "bg-panel/80" : "")
                }
              >
                <span className="font-medium">{row.name}</span>
                <span className="text-ink2">{roleLabel(row.role_tag)}</span>
                <span className="font-mono-num ml-auto">{fmtPrice(row.price)}</span>
                <span className={"font-mono-num text-right " + tone(row.pct_chg)}>{fmtPct(row.pct_chg)}</span>
                <span className="font-mono-num min-w-[72px] text-right text-ink2">
                  {fmtPrice(row.amount_yi, 1)}亿
                </span>
              </div>
            ))}
          </div>
        )}
        <div className="flex flex-wrap items-center justify-between gap-x-3 text-ink2">
          <span>
            {date && date !== choice.day ? (
              <>
                价位核对至 <time className="font-mono-num">{date}</time>
              </>
            ) : (
              "保留加入计划时的记录"
            )}
          </span>
          <Link
            className="inline-flex items-center gap-1 py-1 text-optic"
            href={selectionHref(choice, plan.symbol)}
          >
            {choice.source === "theme"
              ? "回看当日板块"
              : choice.source === "screener"
                ? "回看当日选股"
                : "回看当日研究"}
            <ArrowUpRight size={13} />
          </Link>
        </div>
      </div>
    </details>
  );
}

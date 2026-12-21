"use client";

import { ArrowUpRight, ChevronDown } from "lucide-react";
import { useState } from "react";
import { amount, changeTone, disciplineLabels, mistakeLabels, thesisLabels, type Fill } from "./journal";
import { executionLabels, type Round } from "./growthProfile";
import { PlanEvidence } from "./TradeInsights";
import { TradeReplayLink } from "./TradeReplayLink";

function Source({ row, review }: { row: Fill; review: (seq: number) => void }) {
  return (
    <div className="space-y-1.5 rounded-subtle bg-panel px-3 py-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="font-mono-num text-ink2">{row.at.replace("T", " ")}</span>
        <span>
          {row.side === "buy" ? "买入" : "卖出"} <b className="font-mono-num">{row.quantity}</b> 股
        </span>
        <span className="font-mono-num">{amount(row.price, false, 4)} 元</span>
        <span className="text-ink2">
          费用 <span className="font-mono-num">{amount(row.fee)}</span>
        </span>
      </div>
      <div className="flex flex-wrap gap-x-3">
        <span>{row.thesis ? thesisLabels[row.thesis] : "判断待评"}</span>
        <span>{row.discipline ? disciplineLabels[row.discipline] : "执行待评"}</span>
        {row.mistake && <span className="text-gold">{mistakeLabels[row.mistake]}</span>}
        {row.success && <span className="text-optic">成功案例</span>}
      </div>
      <PlanEvidence fill={row} />
      {row.reason && <p className="break-words text-ink2">成交依据　{row.reason}</p>}
      {row.note && <p className="break-words">复盘　{row.note}</p>}
      {row.lesson && <p className="break-words">下次　{row.lesson}</p>}
      <div className="flex flex-wrap items-center justify-end gap-4">
        <TradeReplayLink fill={row} />
        <button className="inline-flex min-h-8 items-center gap-1 text-optic" onClick={() => review(row.seq)}>
          复盘与更正 <ArrowUpRight size={13} />
        </button>
      </div>
    </div>
  );
}

export function GrowthEvidence({ rounds, review }: { rounds: Round[]; review: (seq: number) => void }) {
  const [limit, setLimit] = useState(8);
  return (
    <div className="space-y-2">
      {rounds.slice(0, limit).map((r) => (
        <details key={r.first.seq} className="group rounded-subtle bg-rail px-3 pb-0.5 open:pb-3">
          <summary className="flex cursor-pointer flex-wrap items-center gap-x-4 gap-y-1 py-2.5">
            <div className="min-w-[8rem]">
              <b>{r.first.name || r.first.symbol}</b>
              <div className="font-mono-num text-[11px] text-ink2">
                {r.first.at.slice(0, 10)} → {r.close}
              </div>
            </div>
            <div className="min-w-0 flex-1 basis-40">
              <span>{executionLabels[r.execution]}</span>
              <div className="flex flex-wrap gap-x-2 text-[11px] text-ink2">
                <span>{r.thesis ? thesisLabels[r.thesis] : "判断待评"}</span>
                {[...r.mistakes].map((m) => (
                  <span key={m} className="text-gold">
                    {mistakeLabels[m]}
                  </span>
                ))}
                {r.success && <span className="text-optic">成功案例</span>}
              </div>
            </div>
            <span className={"font-mono-num ml-auto " + changeTone(r.net)}>
              {r.net == null ? "盈亏待核" : amount(r.net) + " 元"}
            </span>
            <ChevronDown size={14} className="text-ink2 transition-transform group-open:rotate-180" />
          </summary>
          <div className="space-y-1.5">
            <div className="pb-1 text-ink2">
              {r.plan} · {r.entry} · 持有 {r.days} 个自然日 · {r.rows.length} 笔成交
            </div>
            {r.rows.map((row) => (
              <Source key={row.seq} row={row} review={review} />
            ))}
          </div>
        </details>
      ))}
      {limit < rounds.length && (
        <button className="desk-button" onClick={() => setLimit((v) => v + 8)}>
          再看 {Math.min(8, rounds.length - limit)} 轮
        </button>
      )}
    </div>
  );
}

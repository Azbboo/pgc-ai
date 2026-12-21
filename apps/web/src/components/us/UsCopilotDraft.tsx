"use client";

import type { ApiOptionStrategyDraft } from "@pgc-ai/api-contract";
import { Play, TriangleAlert } from "lucide-react";
import { fmtIvPct, fmtUsd } from "@/lib/usOptionsHelpers";
import { OptionTermTooltip } from "./OptionTermTooltip";
import { labReference } from "./labReference";

export function UsCopilotDraft({ draft, load }: { draft: ApiOptionStrategyDraft; load: () => void }) {
  const origin = labReference(draft);
  return (
    <section aria-label="期权策略草案" className="space-y-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-[14px] font-semibold">
          <span className="mr-1.5 text-xs font-medium text-optic">{draft.market_view}</span>
          {draft.strategy_name}
        </h3>
        <button
          type="button"
          onClick={load}
          disabled={!draft.legs.length}
          className="inline-flex min-h-8 items-center gap-1 rounded-subtle bg-gold px-3 font-semibold text-[var(--gold-ink)] hover:brightness-105"
        >
          <Play size={13} />
          载入盈亏沙盘
        </button>
      </div>
      <dl className="flex flex-wrap gap-2 rounded-subtle bg-subtle px-3 py-2 [&>div]:grow [&_dt]:text-[11px] [&_dt]:text-ink2 [&_dd]:mt-1">
        <div>
          <dt>标的参考价</dt>
          <dd className="font-mono-num">{fmtUsd(draft.spot_price)}</dd>
        </div>
        <div>
          <dt>最大亏损</dt>
          <dd className="font-mono-num text-down">
            {draft.max_loss_usd != null ? fmtUsd(draft.max_loss_usd) : "待核对"}
          </dd>
        </div>
        {!!draft.breakevens?.length && (
          <div>
            <dt>盈亏平衡</dt>
            <dd className="font-mono-num text-gold">{draft.breakevens.map((b) => fmtUsd(b)).join(" / ")}</dd>
          </div>
        )}
      </dl>
      <div className="font-mono-num text-[11px] text-gold">
        {origin?.label || "时间待核 · 载入后按假设推演"}
      </div>
      <ol className="grid gap-2" aria-label="草案各腿">
        {draft.legs.map((leg, i) => (
          <li
            key={leg.occ_symbol + "-" + i}
            className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1 rounded-subtle bg-rail/70 px-3 py-2"
          >
            <div>
              <span className={leg.side === "BUY" ? "text-up" : "text-down"}>
                {leg.side === "BUY" ? "买入" : "卖出"}
              </span>
              <span className="font-mono-num">
                {" "}
                {leg.contracts} 张 <OptionTermTooltip term={leg.option_type === "call" ? "Call" : "Put"} />{" "}
                {leg.strike}
              </span>
              <div className="font-mono-num mt-1 text-[11px] text-ink2">{leg.expiration} 到期</div>
            </div>
            <div className="text-right">
              <span className="mr-1 text-[11px] text-ink2">{leg.reference}</span>
              <span className="font-mono-num">{fmtUsd(leg.entry_price)}</span>
              <div className="font-mono-num mt-1 text-[11px] text-ink2">
                <OptionTermTooltip term="IV" /> {fmtIvPct(leg.iv)}
              </div>
            </div>
          </li>
        ))}
      </ol>
      <details className="leading-5 text-ink2">
        <summary className="cursor-pointer text-optic">取价与计算方式</summary>
        <p>{draft.rationale}</p>
      </details>
      {draft.risk_warnings?.map((w, i) => (
        <p key={i} className="flex items-start gap-1.5 text-[11px] leading-4 text-gold">
          <TriangleAlert className="mt-0.5 shrink-0" size={12} />
          {w}
        </p>
      ))}
    </section>
  );
}

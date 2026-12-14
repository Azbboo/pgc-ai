"use client";

import { useState } from "react";
import { ArrowRightLeft, Calculator, ChevronDown, Trash2 } from "lucide-react";
import { useQuoteClock } from "@/hooks/useQuoteClock";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { quoteTitle } from "@/lib/domesticQuote";
import type { PositionSlot } from "@/types/core";
import { useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";
import { PlanEntryStrip } from "../trade/PlanEntries";
import type { usePlans } from "../trade/usePlans";
import { difference, slotQuote, validPrice } from "./slotQuote";
import css from "./SlotPlan.module.css";

const questions = [
  "它仍是当天主线里的领涨股吗？",
  "买点是否在计划的回踩区间，已排除临时追高？",
  "防守位是否清楚，盈亏比是否符合个人纪律？",
];

const states = {
  missing: ["待行情", "text-ink2"],
  incomplete: ["价位待核对", "text-gold"],
  stop: ["触及防守", "text-purpleWarn"],
  target: ["触及目标", "text-optic"],
  near: ["接近观察价", "text-gold"],
  waiting: ["等待区间", "text-ink2"],
};

function Questions() {
  const [marked, setMarked] = useState<number[]>([]);
  return (
    <details className={css.questions}>
      <summary className="flex min-h-8 cursor-pointer items-center gap-1 text-ink2 hover:text-ink1">
        低吸三问 <span className="font-mono-num text-optic">{marked.length}/3</span>
        <ChevronDown size={14} />
      </summary>
      <div className="space-y-1 rounded-xl bg-subtle p-3">
        {questions.map((q, i) => (
          <label className="flex min-h-8 cursor-pointer items-center gap-2" key={q}>
            <input
              type="checkbox"
              className="h-4 w-4 flex-none"
              checked={marked.includes(i)}
              onChange={(e) => setMarked(e.target.checked ? [...marked, i] : marked.filter((k) => k !== i))}
            />
            {q}
          </label>
        ))}
        <p className="text-[11px] text-ink2">仅供本次自查，正式核验请在预案中记录。</p>
      </div>
    </details>
  );
}

export function openSandbox(slot?: PositionSlot) {
  const st = useTerminalStore.getState();
  st.openFullWatch(slot?.symbol, { layoutMode: "single" });
  st.setKlinePeriod("day");
  st.setKlineAdjustMode("none");
  st.setChartPlan(null);
  if (slot)
    st.setCustomPrices({ symbol: slot.symbol, trig: slot.trig, stop: slot.stop, target: slot.target });
  st.setShowRiskSandbox(true);
}

function Ruler({ slot, view }: { slot: PositionSlot; view: ReturnType<typeof slotQuote> }) {
  const { quote, position, valid } = view;
  const levels = [
    ["防守", slot.stop, "text-purpleWarn"],
    ["观察", slot.trig, "text-gold"],
    ["目标", slot.target, "text-optic"],
  ] as const;
  return (
    <div className={css.levels}>
      {valid && (
        <div className={css.ruler} aria-hidden>
          <i
            style={{
              left: position(slot.stop) + "%",
              width: position(slot.target)! - position(slot.stop)! + "%",
            }}
          />
          {levels.map(([name, value, tone]) => (
            <b key={name} className={tone} style={{ left: position(value) + "%" }} />
          ))}
          {quote.price != null && <em style={{ left: position(quote.price) + "%" }} />}
        </div>
      )}
      <dl className="grid grid-cols-3 gap-1">
        {levels.map(([name, value, tone], i) => {
          const dist = difference(quote.price, value);
          return (
            <div key={name} className={i === 1 ? "text-center" : i === 2 ? "text-right" : ""}>
              <dt className="text-[11px] text-ink2">{name}</dt>
              <dd className={"font-mono-num text-[13px] font-medium " + tone}>
                {validPrice(value) ? fmtPrice(value) : "—"}
              </dd>
              {dist != null && (
                <dd className="font-mono-num text-[11px] text-ink2" title={"报价相对" + name + "价的偏离"}>
                  {fmtPct(dist)}
                </dd>
              )}
            </div>
          );
        })}
      </dl>
    </div>
  );
}

export function SlotPlan({
  slot,
  entries,
  settle,
  clear,
}: {
  slot: PositionSlot;
  entries: ReturnType<typeof usePlans>;
  settle: () => void;
  clear: () => void;
}) {
  const tick = useRealtimeTickStore((s) => s.liveTicks[slot.symbol]);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const view = slotQuote(slot, tick, useQuoteClock());
  const { quote, status } = view;
  const [label, tone] = states[status];
  return (
    <article className={css.plan} aria-label={slot.name + "核心计划"}>
      <div className={css.line}>
        <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2">
          <span className={css.index}>{slot.slot_idx + 1}</span>
          <button
            type="button"
            data-preview-symbol={slot.symbol}
            data-stock-name={slot.name}
            onClick={() => selectStock(slot.symbol, true)}
            className="min-w-0 text-left font-semibold hover:text-optic"
          >
            <span className="mr-1.5 break-all text-[15px]">{slot.name}</span>
            <span className="font-mono-num text-[11px] font-normal text-ink2">
              {slot.symbol.split(".")[0]}
            </span>
          </button>
          <span className="ml-auto whitespace-nowrap text-ink2">
            计划仓位{" "}
            <b className="font-mono-num font-medium text-ink1">
              {Number.isFinite(slot.planned_pct) ? slot.planned_pct + "%" : "—"}
            </b>
          </span>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1" title={quoteTitle(quote)}>
          {quote.price != null && (
            <>
              <b className="font-mono-num text-[18px]">{fmtPrice(quote.price)}</b>
              <span
                className={
                  "font-mono-num " +
                  (!quote.change ? "text-ink2" : quote.change > 0 ? "text-up" : "text-down")
                }
              >
                {quote.change == null ? "—" : fmtPct(quote.change)}
              </span>
              <span className="font-mono-num text-[11px] text-ink2">
                {quote.stamp} {quote.current ? "同步" : "收盘"}
              </span>
            </>
          )}
          <span
            className={"whitespace-nowrap " + tone}
            title={status === "near" ? "距原观察价不超过 2.5%" : undefined}
          >
            {label}
          </span>
        </div>
        <Ruler slot={slot} view={view} />
        {slot.note && <p className="break-words text-ink2">{slot.note}</p>}
      </div>
      <div className={css.control}>
        <PlanEntryStrip
          query={entries}
          id={"slot:" + slot.slot_idx}
          symbol={slot.symbol}
          lockedAt={slot.locked_at}
        />
        <div className={css.actions}>
          <Questions />
          <button
            type="button"
            className="desk-button"
            title="把原盯盘价带入主图试算"
            onClick={() => openSandbox(slot)}
          >
            <Calculator size={14} />
            试算
          </button>
          <button type="button" onClick={settle} className="desk-button">
            <ArrowRightLeft size={14} />
            记复盘
          </button>
          <button
            type="button"
            onClick={clear}
            title="清空"
            aria-label={"清空计划 " + (slot.slot_idx + 1)}
            className="desk-button ml-auto hover:!text-up"
          >
            <Trash2 size={15} />
          </button>
        </div>
      </div>
    </article>
  );
}

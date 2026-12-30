"use client";

import { useState } from "react";
import { ChevronDown } from "lucide-react";
import { fmtPct, fmtPrice, safeNum } from "@/lib/formatters";
import type { IntradayTrace, StrategyTimelineItem, TimelineEvent } from "@/types/terminal";
import styles from "./IntradayTimeline.module.css";

export type SignalActions = {
  inPoolSet: Set<string>;
  analyzing: boolean;
  onSelectStock: (symbol: string) => void;
  onAddBattlePlan: (symbols: string[], sourceTag: string, strategyId: string) => void;
};

const eventNames: Record<TimelineEvent["type"], string> = {
  FIRST_HIT: "首触", LIMIT_UP: "封板", REENTRY: "重入", FADED: "退出",
};

const legacyTrailNames: Record<string, string> = {
  竞价猎手: "竞价精选",
  竞价猎手抢筹: "竞价精选",
  "09:25 竞价猎手": "09:25 竞价精选",
  auction_hunter: "竞价精选",
  v6_steady: "竞价稳健",
};

function normalizeTrailName(name: string) {
  const trimmed = name.trim();
  return legacyTrailNames[trimmed] ?? legacyTrailNames[trimmed.toLowerCase()] ?? name;
}

export function signalTag(item: StrategyTimelineItem) {
  const rawName = item.strategy_trail[0]?.short_name || item.first_signal_tag || "盘中信号";
  const name = normalizeTrailName(rawName);
  const tag = `首触${item.first_seen_at}·${fmtPrice(item.first_price)}·${name}`;
  return Array.from(tag).slice(0, 32).join("");
}

export function direction(pct: number | null, filled = false) {
  const value = safeNum(pct);
  if (value > 0) return filled ? "text-up bg-up/10" : "text-up";
  if (value < 0) return filled ? "text-down bg-down/10" : "text-down";
  return filled ? "text-ink1 bg-subtle" : "text-ink1";
}

export function IntradayTraceBadge({ trace }: { trace: IntradayTrace }) {
  const title = [
    "首触价 ¥" + fmtPrice(trace.first_price),
    "触发后最高 " + fmtPct(trace.max_gain_after_pct) + (trace.peak_at ? " " + trace.peak_at : ""),
    "累计命中 " + safeNum(trace.hit_count) + " 次",
  ].join(" · ");
  return (
    <div title={title} className={`font-mono-num tabular-nums mt-1 w-fit rounded px-1 py-0.5 text-[11px] ${direction(trace.after_trigger_pct, true)}`}>
      首触 {trace.first_seen_at} · 触发后 {fmtPct(trace.after_trigger_pct)}
      {trace.status === "LIMIT_UP" && <b className="ml-1 text-up">封板</b>}
      {safeNum(trace.reentry_count) > 0 && <b className="ml-1 text-gold">重入</b>}
    </div>
  );
}

function SignalTrail({ item, aggregate }: { item: StrategyTimelineItem; aggregate: boolean }) {
  if (!aggregate || !item.strategy_trail.length) {
    return (
      <div className="text-ink2" title={item.first_reason}>
        {normalizeTrailName(item.first_signal_tag)} <span className="font-mono-num tabular-nums">{fmtPrice(item.first_score, 0)}分</span>
      </div>
    );
  }
  const trail = item.strategy_trail.map((entry) => `${entry.first_seen_at} ${normalizeTrailName(entry.short_name)}`);
  return (
    <div className={`font-mono-num tabular-nums text-ink2 ${styles.trail}`} title={trail.join(" → ")}>
      {trail.slice(0, 3).map((label, i) => <span key={item.strategy_trail[i].strategy_id}>{i ? " → " : ""}{label}</span>)}
      {trail.length > 3 && <b className="ml-1 text-optic">+{trail.length - 3}</b>}
    </div>
  );
}

function SignalState({ item }: { item: StrategyTimelineItem }) {
  const hits = safeNum(item.hit_count);
  const reentries = safeNum(item.reentry_count);
  if (item.status === "LIMIT_UP") return <b className="rounded bg-up/10 px-1.5 py-0.5 text-up">触发后封板</b>;
  if (item.status === "FADED") {
    return (
      <>
        <span className="rounded bg-subtle px-1.5 py-0.5 text-ink2">{item.exited_at ? "退出 " + item.exited_at : "已退出"}</span>
        {hits <= 1 && <span className="text-[10px] text-ink2">闪现</span>}
      </>
    );
  }
  return (
    <>
      <b className="rounded bg-optic/10 px-1.5 py-0.5 text-optic">仍在榜{hits > 1 && ` · ${hits}次`}</b>
      {reentries > 0 && <span className="text-gold">{reentries === 1 ? "二次重入" : `重入${reentries}次`}</span>}
    </>
  );
}

type RowProps = {
  item: StrategyTimelineItem;
  actions: SignalActions;
  aggregate: boolean;
  historical?: boolean;
  closed: boolean;
  segment?: string;
};

export function IntradayTimelineRow({ item, actions, aggregate, historical, closed, segment }: RowProps) {
  const [expanded, setExpanded] = useState(false);
  const { inPoolSet, analyzing, onSelectStock, onAddBattlePlan } = actions;
  const inPool = inPoolSet.has(item.symbol);
  const settled = (historical || closed) && Number.isFinite(item.close_price);
  const after = settled ? item.close_after_trigger_pct : item.after_trigger_pct;
  const events = item.events.map((event) =>
    `${event.at} ${eventNames[event.type]} ¥${fmtPrice(event.price)}`
  ).join(" → ");
  const open = () => onSelectStock(item.symbol);
  return (
    <article
      className={styles.row}
      data-preview-symbol={item.symbol}
      data-stock-name={item.name}
      data-preview-day={historical ? item.trade_date : undefined}
    >
      <div className={`font-mono-num tabular-nums ${styles.clock}`}>
        <i aria-hidden data-status={item.status} />
        <time className="text-xs font-bold text-ink1">{item.first_seen_at}</time>
        {segment && <span className="rounded bg-subtle px-1 text-[10px] text-ink2" title={segment}>{segment.split(" ").at(-1)}</span>}
      </div>
      <div className={styles.identity}>
        <div className="flex flex-wrap items-baseline gap-x-1.5">
          <button type="button" data-preview-target onClick={open} className="text-[13px] font-bold text-ink1 hover:text-optic">
            {item.name}
          </button>
          <span className="font-mono-num tabular-nums">{item.code}</span>
          {item.industry}
        </div>
        <SignalTrail item={item} aggregate={aggregate} />
      </div>
      <div className={`font-mono-num tabular-nums ${styles.metrics}`}>
        <div>
          <div>首触 <b className="text-ink1">¥{fmtPrice(item.first_price)}</b></div>
          <span className={direction(item.first_pct_chg)}>({fmtPct(item.first_pct_chg)})</span>
        </div>
        <div>
          <div>{settled ? "收盘" : "现价"} <b className="text-ink1">¥{fmtPrice(settled ? item.close_price : item.latest_price)}</b></div>
          <strong className={`${direction(after, true)} inline-block rounded px-1.5 py-0.5 text-xs`}>
            {settled ? "触发至收盘" : "触发后"} {fmtPct(after)}
          </strong>
          {Number.isFinite(item.t1_after_trigger_pct) && (
            <div className={direction(item.t1_after_trigger_pct)}>次日 {fmtPct(item.t1_after_trigger_pct)}</div>
          )}
        </div>
        <div>
          <div>最高 <b className={direction(item.max_gain_after_pct)}>{fmtPct(item.max_gain_after_pct)}</b>
            {item.peak_at && <time className="font-mono-num tabular-nums"> {item.peak_at}</time>}</div>
          <div>回撤 <span className={direction(item.max_drawdown_after_pct)}>{fmtPct(item.max_drawdown_after_pct)}</span>
            {item.trough_at && <time className="font-mono-num tabular-nums"> {item.trough_at}</time>}</div>
        </div>
      </div>
      <div className={styles.controls}>
        <div className={`font-mono-num tabular-nums ${styles.status}`}>
          {item.events.length > 1 ? (
            <button
              type="button"
              aria-expanded={expanded}
              aria-label={`${item.name}状态变化`}
              title={events}
              onClick={() => setExpanded(!expanded)}
              className="flex flex-wrap items-center justify-end gap-1 hover:text-optic"
            >
              <SignalState item={item} />
              <ChevronDown size={12} className={expanded ? "rotate-180" : ""} />
            </button>
          ) : <SignalState item={item} />}
        </div>
        <div className="flex items-center justify-end gap-1">
          <button type="button" className={styles.open} data-preview-target onClick={open}>看盘</button>
          {!historical && (
            <button
              type="button"
              disabled={analyzing || inPool}
              className={inPool ? "rounded bg-subtle px-2 py-1 text-ink2" : "rounded bg-optic/10 px-2 py-1 font-semibold text-optic hover:bg-optic/15"}
              onClick={() => onAddBattlePlan([item.symbol], signalTag(item), item.strategy_id)}
            >
              {inPool ? "已在预案" : "入待买"}
            </button>
          )}
        </div>
      </div>
      {expanded && item.events.length > 1 && (
        <div className={`font-mono-num tabular-nums rounded bg-subtle px-2 py-1 text-ink1 ${styles.events}`}>{events}</div>
      )}
    </article>
  );
}

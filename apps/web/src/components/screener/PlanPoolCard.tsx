"use client";

import Link from "next/link";
import { useState } from "react";
import { BellPlus, ShieldCheck } from "lucide-react";
import { PriceRulerBar } from "@/components/shared/PriceRulerBar";
import { PlanEntryStrip } from "@/components/trade/PlanEntries";
import { recordPlanHref } from "@/components/trade/journal";
import { resolveEntry } from "@/components/trade/planBindings";
import type { usePlans } from "@/components/trade/usePlans";
import { fmtPct, fmtPrice, safeNum } from "@/lib/formatters";
import { formatPoolPatternLabel, formatPoolText } from "@/lib/poolLabels";
import { activePoolItem, hasPoolLevels, poolLevels } from "@/lib/researchPoolLevels";
import type { ResearchPoolItem, StockContextMenuState } from "@/types/terminal";
import { PoolCardSummary } from "./PoolCardSummary";
import { PoolEntryForm } from "./PoolEntryForm";
import { RemoveObservation } from "./RemoveObservation";
import css from "./PlanPoolCard.module.css";

export interface PoolActions {
  onUpdatePlannedPct: (item: ResearchPoolItem, pct: number) => void;
  onSyncWatchAndAlerts: (item: ResearchPoolItem) => void;
  onTransitionPool?: (
    item: ResearchPoolItem,
    action: "CONFIRM_ENTRY" | "MARK_EXITED" | "ELIMINATE" | "RESET_WATCH",
    entry?: { price: number; alert: boolean }
  ) => Promise<boolean>;
  onDeletePool: (item: ResearchPoolItem) => Promise<boolean>;
  onOpenContextMenu: (ctx: StockContextMenuState) => void;
}

type Props = PoolActions & {
  item: ResearchPoolItem;
  entries: ReturnType<typeof usePlans>;
  inspect: () => void;
};

export function PlanPoolCard({
  item, entries, inspect, onUpdatePlannedPct, onSyncWatchAndAlerts, onTransitionPool, onDeletePool, onOpenContextMenu,
}: Props) {
  const [expanded, setExpanded] = useState(false);
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const active = activePoolItem(item);
  const holding = item.lifecycle_stage === "HOLDING";
  const archived = item.lifecycle_stage === "ELIMINATED" || item.lifecycle_stage === "EXITED";
  const levels = poolLevels(item);
  const id = "pool:" + item.pool_id;
  const plan = active && entries.isEnabled && !entries.isError && resolveEntry(entries.data ?? [], id, item.symbol);
  const pct = safeNum(item.planned_pct);
  const audit = item.audit_t1_close_pct;
  const { why_watch, trade_date, key_points, v3_gate } = item.ai_summary;
  const tags = [...new Set([item.pattern_label, item.source_tag, item.entry_mode_label]
    .map(formatPoolPatternLabel).filter(Boolean))];

  return (
    <article
      className={css.card}
      onContextMenu={(event) => {
        event.preventDefault();
        onOpenContextMenu({ x: event.clientX, y: event.clientY, symbol: item.symbol, name: item.name });
      }}
    >
      <PoolCardSummary
        item={item}
        expanded={expanded}
        toggle={() => setExpanded((value) => !value)}
        inspect={inspect}
        summary={levels ? (
          <span className="font-mono-num">
            低吸 {fmtPrice(levels.low)}~{fmtPrice(levels.trig)} · 止损 {fmtPrice(levels.stop)}
          </span>
        ) : "待设价位"}
      >
        <button onClick={inspect} data-preview-symbol={item.symbol} data-stock-name={item.name}>看图</button>
        {active && (plan && plan.version ? (
          <Link className={css.record} href={recordPlanHref(plan)}>记成交</Link>
        ) : (
          <button className={css.record} disabled={entries.isLoading} title="重新核对预案后记成交"
            onClick={() => { setExpanded(true); void entries.refetch(); }}>记成交</button>
        ))}
      </PoolCardSummary>
      {expanded && (
        <div className={css.drawer}>
          <div className="flex flex-wrap gap-x-2 text-[11px] text-ink2">
            {tags.map((tag) => <span key={tag}>{tag}</span>)}
            {trade_date && <span>行情截至 <time className="font-mono-num">{trade_date}</time></span>}
            {item.lifecycle_stage === "WATCHING" && safeNum(item.watch_days) > 0 && (
              <span>观察第 <span className="font-mono-num">{item.watch_days}</span> 日</span>
            )}
            {item.alerts_mounted && <span className="text-optic">已挂提醒</span>}
          </div>
          {levels && hasPoolLevels(item) && (
            <PriceRulerBar
              priceLabel="快照"
              poolId={item.pool_id}
              basis={item.tp1_price && item.trailing_stop ? "结构防守价与分批止盈第一目标。" : undefined}
              symbol={levels.canTrack ? item.symbol : undefined}
              name={item.name}
              price={item.ai_summary.price}
              stopPrice={levels.stop}
              strikeLow={levels.low}
              strikeHigh={levels.trig}
              targetPrice={levels.target}
              ma5={item.ma5 ?? item.ai_summary.ma5 ?? undefined}
              ma10={item.ma10 ?? item.ai_summary.ma10 ?? undefined}
              peakChip={item.peak_chip ?? item.ai_summary.peak_chip ?? undefined}
            />
          )}
          {levels?.conflict && <p className="text-gold">{levels.conflict}</p>}
          {why_watch && <p>{formatPoolText(why_watch)}</p>}
          {Number.isFinite(item.entry_price) && (
            <span className="text-ink2">入场价 <b className="font-mono-num text-ink1">{fmtPrice(item.entry_price)}</b></span>
          )}
          {!!v3_gate?.checks?.length && (
            <details className="text-[11px] text-ink2">
              <summary className="cursor-pointer hover:text-ink1">
                <ShieldCheck size={13} className="mr-1 inline text-optic" />观察条件符合{" "}
                <span className="font-mono-num">{v3_gate.checks.filter((x) => x.ok).length} / {v3_gate.checks.length}</span>
              </summary>
              <ul className="mt-1 grid gap-1">
                {v3_gate.checks.map((check) => (
                  <li key={check.label}>
                    <span className={check.ok ? "text-optic" : "text-gold"}>{check.ok ? "符合" : "待核对"}</span>{" "}
                    {formatPoolText(check.detail)}
                  </li>
                ))}
              </ul>
            </details>
          )}
          {!!key_points?.length && (
            <ul className="text-[11px] text-ink2">
              {key_points.slice(0, 3).map((point, i) => (
                <li key={i}>
                  <b className={point.ok ? "text-ink1" : "text-gold"}>{point.ok ? "符合" : "待核对"} · {formatPoolText(point.label)}</b>{" "}
                  {formatPoolText(point.detail)}
                </li>
              ))}
            </ul>
          )}
          {item.exit_reason && <p className="text-gold">{formatPoolText(item.exit_reason)}</p>}
          {audit != null && Number.isFinite(audit) && (
            <p className="flex justify-between gap-2 rounded bg-subtle px-2 py-1 text-[11px]">
              <span>{formatPoolText(item.audit_note) || "次日已验真"}</span>
              <span className={"font-mono-num shrink-0 " + (audit >= 0 ? css.positive : css.negative)}>
                次日 {fmtPct(audit)}
              </span>
            </p>
          )}
          {active && (
            <>
              <div role="group" aria-label={item.name + "计划仓位"} className={css.size}>
                <span className="mr-auto text-ink2">计划仓位</span>
                {[...new Set([0, 5, 10, 15, 20, 30, pct])].sort((a,b) => a - b).map((size) => (
                  <button key={size} className="font-mono-num tabular-nums" aria-pressed={pct === size}
                    onClick={() => { if (pct !== size) onUpdatePlannedPct(item, size); }}>
                    {size}%
                  </button>
                ))}
              </div>
              <PlanEntryStrip query={entries} id={id} symbol={item.symbol} showRecord={false} />
            </>
          )}
          <div className={css.actions}>
            {active && (
              <button disabled={!levels?.canTrack} onClick={() => onSyncWatchAndAlerts(item)}
                title={levels?.canTrack ? "同步到自选并添加低吸和止损提醒" : "请先核对价位"}
                className="inline-flex items-center gap-1 text-optic">
                <BellPlus size={13} />挂载提醒
              </button>
            )}
            {onTransitionPool && active && !holding && (
              <>
                <button aria-expanded={editing} onClick={() => setEditing(!editing)}>更新防守</button>
                <button onClick={() => void onTransitionPool(item, "ELIMINATE")}>观察淘汰</button>
              </>
            )}
            {onTransitionPool && active && holding && (
              <button onClick={() => void onTransitionPool(item, "MARK_EXITED")}>标记了结</button>
            )}
            {onTransitionPool && archived && (
              <button onClick={() => void onTransitionPool(item, "RESET_WATCH")}>重新观察</button>
            )}
            <RemoveObservation item={item} remove={onDeletePool} />
          </div>
          {editing && active && !holding && onTransitionPool && (
            <PoolEntryForm savingEntry={saving} onCancel={() => setEditing(false)}
              onSave={async (entry) => {
                setSaving(true);
                try {
                  if (await onTransitionPool(item, "CONFIRM_ENTRY", entry)) setEditing(false);
                } finally {
                  setSaving(false);
                }
              }}
            />
          )}
        </div>
      )}
    </article>
  );
}

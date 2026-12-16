"use client";

import { useId, useState } from "react";
import { ArrowRight, ChevronDown } from "lucide-react";
import type { StrategyTimelineItem } from "@/types/terminal";
import { cnSession } from "@/lib/domesticSession";
import { IntradayTimelineRow, type SignalActions } from "./IntradayTimelineRow";
import styles from "./IntradayTimeline.module.css";

export function FadedSignalsSection({ items, actions, aggregate, onTimeline }: {
  items: StrategyTimelineItem[];
  actions: SignalActions;
  aggregate: boolean;
  onTimeline: () => void;
}) {
  const [open, setOpen] = useState(false);
  const listId = useId();
  const now = cnSession(new Date());
  if (!items.length) return null;
  return (
    <section className={styles.faded}>
      <div className="flex flex-wrap items-center justify-between gap-1 bg-subtle px-2 py-1 text-[11px] sm:text-xs">
        <button type="button" aria-expanded={open} aria-controls={listId} onClick={() => setOpen(!open)}
          className="flex min-h-8 items-center gap-1 font-medium text-ink1 hover:text-optic">
          <ChevronDown size={14} className={open ? "rotate-180" : ""} />
          含今日已退出 / 触发后封板 <span className="font-mono-num tabular-nums">({items.length})</span>
        </button>
        <button type="button" onClick={onTimeline} className="flex min-h-8 items-center gap-1 font-medium text-optic">
          查看全天时间轴 <ArrowRight size={13} />
        </button>
      </div>
      <div id={listId} hidden={!open} data-preview-list="今日曾触发">
        {open && items.map((item) => (
          <IntradayTimelineRow key={item.symbol} item={item} actions={actions} aggregate={aggregate}
            closed={item.trade_date < now.day || now.minute >= 900} />
        ))}
      </div>
    </section>
  );
}

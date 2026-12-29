"use client";

import { Filter } from "lucide-react";
import type { FocusRejectedItem } from "@/types/review";
import { StockName, type BriefingActions } from "./BriefingStockActions";
import css from "./Briefing.module.css";

interface BriefingRejectedAuditProps {
  items: FocusRejectedItem[];
  actions: BriefingActions;
}

export function BriefingRejectedAudit({ items, actions }: BriefingRejectedAuditProps) {
  if (actions.hidden || !items.length) return null;
  return (
    <details className={css.rejected} aria-label="已剔除降噪审计区">
      <summary>
        <Filter size={14} aria-hidden />
        <span>已剔除 / 降噪审计（{items.length} 只）</span>
        <span className={css.rejectedHint}>识破蹭概念或催化错配，仅作只读核查</span>
      </summary>
      {items.map((item) => (
        <article key={item.symbol} className={css.rejectedRow}>
          <div className="flex flex-wrap items-center gap-2">
            <StockName stock={{ ...item, pct_chg: null }} actions={actions} />
            <span className="font-mono-num text-ink2">{item.code}</span>
            {item.mainline_tag && (
              <span className="rounded-subtle border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] font-medium text-ink2">
                {item.mainline_tag}
              </span>
            )}
            <span className="inline-flex items-center gap-1 rounded-subtle border border-purpleWarn/45 bg-purpleWarn/10 px-1.5 py-0.5 text-[10px] font-semibold text-ink1">
              <span className="h-1.5 w-1.5 rounded-full bg-purpleWarn" aria-hidden />
              <span>研判剔除</span>
            </span>
          </div>
          <p className="text-[11px] text-ink2">{item.ai_reason || "缺少独立催化与核心逻辑支撑，已降噪剔除。"}</p>
          <div className={css.actions}>
            <button type="button" onClick={() => actions.onSelect(item.symbol)}>看详情</button>
          </div>
        </article>
      ))}
    </details>
  );
}

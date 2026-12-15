"use client";

import { ChevronDown, ChevronUp } from "lucide-react";
import type { ReactNode } from "react";
import { fmtPct, fmtPrice, safeNum } from "@/lib/formatters";
import { poolGrade, poolStage } from "@/lib/poolLabels";
import type { ResearchPoolItem } from "@/types/terminal";
import css from "./PlanPoolCard.module.css";

type Props = {
  item: ResearchPoolItem;
  inspect: () => void;
  expanded: boolean;
  toggle: () => void;
  summary: ReactNode;
  children: ReactNode;
};

export function PoolCardSummary({ item, inspect, expanded, toggle, summary, children }: Props) {
  const Icon = expanded ? ChevronUp : ChevronDown;
  const pending = item.plan_status === "AI_PENDING";
  const stage = poolStage(item.lifecycle_stage);
  const { price, pct_chg: change, trade_date: day } = item.ai_summary;
  const direction = !Number.isFinite(change) || !change ? "text-ink2" : change > 0 ? css.positive : css.negative;
  return (
    <div className={css.summary}>
      <div className={css.top}>
        <span className={css.grade} data-rank={pending ? "待核对" : item.ai_grade}>
          {pending ? "待核对" : poolGrade(item)}
        </span>
        <button className={css.inspect} title={item.name} onClick={inspect}
          data-preview-symbol={item.symbol} data-stock-name={item.name}>
          <strong>{item.name}</strong>
          <span className="font-mono-num text-ink2">{item.code}</span>
        </button>
        {!pending && (
          <>
            <span className={css.stage} data-stage={stage}>{stage}</span>
            <span className="font-mono-num" title="计划仓位">{safeNum(item.planned_pct)}%</span>
          </>
        )}
        <div className={css.quote + " font-mono-num"} title={day ? "行情截至 " + day : "参考行情"}>
          <strong>{fmtPrice(price)}</strong>
          <span className={direction}>{fmtPct(change)}</span>
        </div>
        <button type="button" className={css.fold} aria-expanded={expanded}
          aria-label={(expanded ? "收起" : "展开") + item.name + "预案详情"} onClick={toggle}>
          <Icon size={14} />
        </button>
      </div>
      <div className={css.bottom}>
        <div className={css.levels}>{summary}</div>
        {children}
      </div>
    </div>
  );
}

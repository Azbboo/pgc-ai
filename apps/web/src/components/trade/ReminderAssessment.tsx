"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import type { ApiAlertAssessment } from "@pgc-ai/api-contract";
import { BellRing } from "lucide-react";
import { useState } from "react";
import type { MonitorRule } from "@/types/core";
import { levelLabel, levels, type PlanRecord } from "./planModel";

export const outcomes = {
  hit: "到价且收到",
  false: "未到价却收到",
  miss: "到价未收到",
  quiet: "未到价也没收到",
  unknown: "暂时无法判断",
} as const;

export function optionsFor(book: PlanRecord | undefined, rules: MonitorRule[]) {
  if (!book || book.action === "archive") return [];
  return rules.flatMap((r) => {
    const link = r.plan_link;
    if (
      !r.enabled ||
      r.plan_stale ||
      r.over_limit_paused ||
      r.symbol !== book.terms.symbol ||
      link?.plan_id !== book.plan_id ||
      link.plan_version !== book.version
    )
      return [];
    const field = levels.find((k) => k === link.field);
    if (!field || book.terms.scenarios[book.terms.primary]?.[field] !== r.threshold) return [];
    return [{ rule_id: r.rule_id, field, threshold: r.threshold }];
  });
}

export function ReminderAssessment({
  options,
  value,
  onChange,
}: {
  options: ReturnType<typeof optionsFor>;
  value?: ApiAlertAssessment;
  onChange: (v?: ApiAlertAssessment) => void;
}) {
  const [chosen, setChosen] = useState<string>();
  const selected = options.find((o) => o.rule_id === (value?.rule_id ?? chosen)) ?? options[0];
  if (!selected && !value) return null;
  if (value && !options.some((o) => o.rule_id === value.rule_id && o.field === value.field)) {
    return (
      <div className="rounded-subtle bg-gold/10 p-3 text-gold" role="alert">
        这条提醒已变动。
        <button className="desk-button" onClick={() => onChange()}>
          清除反馈
        </button>
      </div>
    );
  }
  return (
    <fieldset className="min-w-0 space-y-2 rounded-subtle bg-subtle p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="flex items-center gap-1.5 font-semibold">
          <BellRing size={14} />
          核对到价提醒 · 选填
        </span>
        <PrecisionSelect
          variant="field"
          aria-label="核对的提醒"
          value={selected.rule_id}
          className="!w-auto"
          size="xs"
          onChange={(nextValue) => {
            setChosen(nextValue);
            onChange();
          }}
          options={options.map((o) => [
            o.rule_id,
            `${levelLabel[o.field]} ${o.field === "stop" || o.field === "low" ? "≤" : "≥"} ${o.threshold.toFixed(2)}`,
          ] as const)}
        />
      </div>
      <div className="flex flex-wrap gap-1.5">
        {(Object.keys(outcomes) as ApiAlertAssessment["outcome"][]).map((outcome) => {
          const active = value?.outcome === outcome;
          return (
            <button
              className="desk-button"
              key={outcome}
              aria-pressed={active}
              onClick={() =>
                onChange(active ? undefined : { rule_id: selected.rule_id, field: selected.field, outcome })
              }
            >
              {outcomes[outcome]}
            </button>
          );
        })}
      </div>
      <p className="text-ink2">
        只核对本版启用期间的提醒。暂停或静默期间请选“暂时无法判断”。反馈会按周匿名汇总，再次点击可取消。
      </p>
    </fieldset>
  );
}

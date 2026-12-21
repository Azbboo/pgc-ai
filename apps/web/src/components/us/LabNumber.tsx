"use client";

import { useState, type ComponentPropsWithoutRef } from "react";

type Props = Omit<ComponentPropsWithoutRef<"input">, "type" | "value" | "onChange"> & {
  value: number;
  onValue: (value: number) => void;
};

/** Zero denotes an unfilled required input. Keep intermediate text such as 0. while typing. */
export function LabNumber({ value, onValue, className, ...props }: Props) {
  const [draft, setDraft] = useState<{ value: number; text: string } | null>(null);
  const active = draft && Math.abs(draft.value - value) < 1e-9;
  return <input type="number" inputMode="decimal" placeholder="待填"
    className={`placeholder:text-ink2 ${className ?? ""}`}
    value={active ? draft.text : value || ""}
    onChange={e => {
      const next = e.target.valueAsNumber || 0;
      setDraft({ value: next, text: e.target.value });
      onValue(next);
    }}
    onBlur={() => setDraft(null)}
    {...props} />;
}

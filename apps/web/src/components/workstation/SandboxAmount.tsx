"use client";

import { useState } from "react";
import { useTerminalStore } from "@/stores/useTerminalStore";

export function Amount({
  value,
  onChange,
  title,
  max = 999999,
}: {
  value: number;
  onChange: (next: number) => void;
  title: string;
  max?: number;
}) {
  const [draft, setDraft] = useState<{ value: number; text: string }>();
  const typing = draft && draft.value === value;
  return (
    <input
      className="font-mono-num tabular-nums"
      inputMode="decimal"
      aria-label={title}
      aria-invalid={!(value > 0 && value <= max)}
      autoComplete="off"
      maxLength={12}
      value={typing ? draft.text : value > 0 ? value.toFixed(2) : ""}
      placeholder="—"
      onFocus={(e) => e.currentTarget.select()}
      onChange={(e) => {
        const text = e.target.value.trim();
        const n = Number(text);
        const ready = /^\d*\.?\d{0,2}$/.test(text) && n > 0 && n <= max;
        const amount = ready ? n : 0;
        setDraft({ text, value: amount });
        onChange(amount);
      }}
      onBlur={() => {
        if (value > 0) setDraft(undefined);
      }}
    />
  );
}

export const money = (n: number) =>
  n >= 1e5 ? (n / 1e4).toFixed(2) + " 万" : n.toLocaleString("zh-CN", { maximumFractionDigits: 2 }) + " 元";

// An incomplete input disables this form only. The other view keeps the last valid budget.
export function useSandboxBudget() {
  const capital = useTerminalStore((s) => s.sandboxCapitalWan);
  const risk = useTerminalStore((s) => s.sandboxRiskPct);
  const setBudget = useTerminalStore((s) => s.setSandboxConfig);
  const [invalidCapital, setInvalidCapital] = useState<number>();
  const [invalidRisk, setInvalidRisk] = useState<number>();
  const capitalWan = invalidCapital === capital ? 0 : capital;
  const riskPct = invalidRisk === risk ? 0 : risk;
  function setCapitalWan(next: number) {
    setInvalidCapital(next ? undefined : capital);
    if (next) setBudget({ capitalWan: next });
  }
  function setRiskPct(next: number) {
    setInvalidRisk(next ? undefined : risk);
    if (next) setBudget({ riskPct: next });
  }
  return { capitalWan, riskPct, setCapitalWan, setRiskPct };
}

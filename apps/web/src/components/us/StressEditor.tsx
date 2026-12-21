"use client";

import type { ApiStressCase, ApiStressRequest } from "@pgc-ai/api-contract";
import { Plus, Trash2 } from "lucide-react";
import { cases } from "./stressPlan";

const field =
  "font-mono-num h-8 w-full min-w-0 rounded-subtle bg-rail px-2 text-ink1 outline-none focus:ring-1 focus:ring-optic invalid:ring-1 invalid:ring-gold";
const common = [
  ["spot", "标的价", 0.0001, 1_000_000],
  ["rate_pct", "年利率 %", -10, 50],
  ["fee_per_contract", "手续费 / 张", 0, 500],
  ["slippage_per_share", "滑点 / 股", 0, 100],
] as const;
const changes = [
  ["move_pct", "涨跌 %", -95, 300],
  ["iv_points", "波动百分点", -200, 200],
  ["days", "经过天数", 0, 3650],
] as const;

export function StressEditor({
  input: a,
  onChange,
  original,
}: {
  input: ApiStressRequest;
  onChange: (a: ApiStressRequest) => void;
  original: ApiStressRequest;
}) {
  const update = (i: number, patch: Partial<ApiStressCase>) =>
    onChange({ ...a, shocks: a.shocks.map((c, k) => (i === k ? { ...c, ...patch } : c)) });
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <b className="text-sm">共同假设</b>
        <span className="text-[11px] text-ink2">费用及滑点均为单边美元</span>
        <button type="button" className="ml-auto text-optic" onClick={() => onChange(original)}>
          还原
        </button>
      </div>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {common.map(([k, label, min, max]) => (
          <label key={k} className="space-y-1 text-ink2">
            <span>{label}</span>
            <input
              required
              type="number"
              className={field}
              min={min}
              max={max}
              step="any"
              value={Number.isFinite(a[k]) ? a[k] : ""}
              onChange={(e) => onChange({ ...a, [k]: e.target.valueAsNumber })}
            />
          </label>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-1">
        <strong className="mr-auto">情景假设</strong>
        {Object.entries(cases).map(([k, v]) => (
          <button
            key={k}
            type="button"
            className="rounded-subtle bg-subtle px-2 py-1.5 text-ink2 hover:text-optic"
            title="替换下方情景"
            onClick={() => onChange({ ...a, shocks: v })}
          >
            {k}
          </button>
        ))}
        <button
          type="button"
          className="flex h-7 items-center gap-0.5 rounded-subtle px-1 text-optic disabled:opacity-50"
          disabled={a.shocks.length >= 10}
          onClick={() =>
            onChange({
              ...a,
              shocks: [
                ...a.shocks,
                { name: "情景 " + (a.shocks.length + 1), move_pct: 0, iv_points: 0, days: 0 },
              ],
            })
          }
        >
          <Plus size={14} />
          添加
        </button>
      </div>
      <div className="space-y-1.5">
        {a.shocks.map((shock, i) => (
          <div key={i} className="grid grid-cols-[minmax(64px,1.5fr)_1fr_1fr_1fr_24px] items-end gap-1">
            <label className="min-w-0 space-y-1 text-ink2">
              {!i && <span>名称</span>}
              <input
                required
                maxLength={32}
                className={field}
                aria-label={"情景 " + (i + 1) + " 名称"}
                value={shock.name}
                onChange={(e) => update(i, { name: e.target.value })}
              />
            </label>
            {changes.map(([k, label, min, max]) => (
              <label key={k} className="min-w-0 space-y-1 text-ink2">
                {!i && <span className="text-[11px]">{label}</span>}
                <input
                  type="number"
                  required
                  aria-label={"情景 " + (i + 1) + " " + label}
                  className={field}
                  min={min}
                  max={max}
                  step={k === "days" ? 1 : "any"}
                  value={Number.isFinite(shock[k]) ? shock[k] : ""}
                  onChange={(e) => update(i, { [k]: e.target.valueAsNumber })}
                />
              </label>
            ))}
            <button
              type="button"
              aria-label={"移除情景 " + (i + 1)}
              disabled={a.shocks.length === 1}
              className="grid h-8 place-items-center text-ink2 hover:text-up disabled:opacity-30"
              onClick={() => onChange({ ...a, shocks: a.shocks.filter((_, j) => i !== j) })}
            >
              <Trash2 size={14} />
            </button>
          </div>
        ))}
      </div>
      <p className="leading-5 text-ink2">
        预设仅用于测试。涨跌相对基准价，波动变化逐腿加到原隐含波动率上。例如 30% 加 5 个百分点得到 35%。
      </p>
    </div>
  );
}

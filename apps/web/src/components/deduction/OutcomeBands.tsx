"use client";

import { useState } from "react";
import type { ApiSignalReview } from "@pgc-ai/api-contract";
import { useSheetField } from "@/hooks/useSheetField";
import { fmtPct, safeNum } from "@/lib/formatters";
import css from "./SignalReview.module.css";

const labels = [
  "跌幅 ≥ 10%", "跌幅 5% 至不足 10%", "跌幅 3% 至不足 5%", "跌幅不足 3%", "持平",
  "涨幅不足 3%", "涨幅 3% 至不足 5%", "涨幅 5% 至不足 10%", "涨幅 ≥ 10%",
];
const ticks = ["≤−10", "−5", "−3", "微跌", "0", "微涨", "+3", "+5", "≥10"];
const parts = [
  { label: "大肉 ≥+3%", indices: [6, 7, 8], color: "var(--up)" },
  { label: "小赚", indices: [5], color: "rgb(var(--up-rgb) / 0.55)" },
  { label: "平/小亏", indices: [3, 4], color: "rgb(var(--down-rgb) / 0.50)" },
  { label: "大面 ≤-3%", indices: [0, 1, 2], color: "var(--down)" },
];

function distribution(counts?: number[]) {
  const values = ticks.map((_, i) => Math.max(0, safeNum(counts?.[i])));
  const total = values.reduce((a, b) => a + b, 0);
  const ratios = values.map((n) => total ? n / total : 0);
  const read = (i: number) => total ? values[i] + " 只 " + fmtPct(ratios[i] * 100, 1, false) : "—";
  return { total, ratios, read };
}

export function OutcomeBands({ data, choose }: {
  data: ApiSignalReview;
  choose: (n: number | null) => void;
}) {
  const selected = distribution(data.selected_bands);
  const market = distribution(data.market_bands);
  const [hovered, setHovered] = useState<number | null>(null);
  const [expanded, setExpanded] = useSheetField("signals/distribution", true);
  if (!selected.total && !market.total) return <p className={css.noBands}>暂无可评的涨跌分布</p>;
  const peak = Math.max(...selected.ratios, ...market.ratios);
  const height = (ratio: number) => (peak ? ratio / peak * 100 : 0) + "%";
  const picked = data.band == null ? null : data.band + 4;
  const active = hovered ?? picked;
  const visible = expanded || picked != null;
  const read = (i: number) => labels[i] + " · 入选 " + selected.read(i) + " · 同期 " + market.read(i);
  const composition = parts.map(({ label, indices, color }) => {
    const share = indices.reduce((sum, i) => sum + selected.ratios[i], 0) * 100;
    return { label, color, share, pct: fmtPct(share, 1, false) };
  });

  return (
    <section className={css.chart} aria-label="涨跌分布">
      <div className={css.legend}>
        <strong>涨跌分布（%）</strong>
        <span>入选 <b>{selected.total}</b></span>
        {market.total > 0 && <span>同期可比 <b>{market.total}</b></span>}
        {picked == null && (
          <button className="text-optic lg:hidden" aria-expanded={visible} onClick={() => setExpanded(!visible)}>
            {visible ? "收起分布" : "查看涨跌分布"}
          </button>
        )}
      </div>
      <div className={visible ? undefined : "hidden lg:block"}>
        <div className={css.bands} role="group" aria-label="按涨跌幅筛选入选股">
          {ticks.map((tick, i) => {
            const color = i < 4 ? "var(--down)" : i === 4 ? "var(--ink-2)" : "var(--up)";
            return (
              <button key={tick} aria-label={read(i)} aria-pressed={picked === i} data-active={active === i}
                onFocus={() => setHovered(i)} onBlur={() => setHovered(null)}
                onPointerEnter={() => setHovered(i)} onPointerLeave={() => setHovered(null)}
                onClick={() => choose(i === picked ? null : i - 4)}>
                <span aria-hidden>
                  {selected.ratios[i] > 0 && <i style={{ height: height(selected.ratios[i]), background: color }} />}
                  {market.ratios[i] > 0 && <i className={css.reference} style={{ height: height(market.ratios[i]) }} />}
                </span>
                <b>{tick}</b>
              </button>
            );
          })}
        </div>
        <p className="font-mono-num">{active != null ? read(active) : "按各组占比对比，点选一档查看入选股"}</p>
      </div>
      {selected.total > 0 ? (
        <div role="group" aria-label="入选收益构成">
          <div className={css.composition} aria-hidden>
            {composition.map(({ label, color, pct, share }) => (
              <i key={label} title={label + " " + pct} style={{ background: color, width: share + "%" }} />
            ))}
          </div>
          <div className={css.shares}>
            {composition.map(({ label, color, pct }) => (
              <span key={label}><i style={{ background: color }} />{label} <b>{pct}</b></span>
            ))}
          </div>
        </div>
      ) : <p>入选股暂无可评样本</p>}
    </section>
  );
}

"use client";

import { useState } from "react";
import { scaleLinear } from "d3";
import { useSheetField } from "@/hooks/useSheetField";
import { useSmallWorkspace } from "@/hooks/useNarrowScreen";
import type { ApiSignalReview } from "@pgc-ai/api-contract";
import { fmtPct } from "@/lib/formatters";
import css from "./SignalReview.module.css";

const labels = [
  "跌幅 ≥ 10%",
  "跌幅 5% 至不足 10%",
  "跌幅 3% 至不足 5%",
  "跌幅不足 3%",
  "持平",
  "涨幅不足 3%",
  "涨幅 3% 至不足 5%",
  "涨幅 5% 至不足 10%",
  "涨幅 ≥ 10%",
];
const ticks = ["≤−10", "−5", "−3", "微跌", "0", "微涨", "+3", "+5", "≥10"];

export function OutcomeBands({
  data,
  choose,
}: {
  data: ApiSignalReview;
  choose: (n: number | null) => void;
}) {
  const selected = data.selected_bands ?? [];
  const market = data.market_bands ?? [];
  const rated = selected.reduce((a, b) => a + b, 0);
  const coverage = market.reduce((a, b) => a + b, 0);
  const [hovered, setHovered] = useState<number | null>(null);
  const small = useSmallWorkspace();
  const [opened, setOpened] = useSheetField<boolean | undefined>("signals/distribution", undefined);
  const visible = !small || (opened ?? data.band != null);
  if (!rated && !coverage) return null;
  const values = (ns: number[], total: number) => ns.map((n) => (total ? n / total : 0));
  const obs = values(selected, rated);
  const base = values(market, coverage);
  const y = scaleLinear()
    .domain([0, Math.max(...obs, ...base)])
    .range([0, 55]);
  const picked = data.band == null ? null : data.band + 4;
  const active = hovered ?? picked;
  const read = (i: number) => {
    const a = rated ? selected[i] + " 只 " + fmtPct(obs[i] * 100, 1, false) : "—";
    const b = coverage ? market[i] + " 只 " + fmtPct(base[i] * 100, 1, false) : "—";
    return labels[i] + " · 入选 " + a + " · 同期 " + b;
  };
  return (
    <div className={css.chart}>
      <div className={css.legend}>
        {small ? (
          <button className="mr-auto text-optic" aria-expanded={visible} onClick={() => setOpened(!visible)}>
            {visible ? "收起分布" : "查看涨跌分布"}
          </button>
        ) : (
          <strong>
            涨跌分布 <span>（%）</span>
          </strong>
        )}
        <span>
          入选 <b>{rated}</b>
        </span>
        {coverage > 0 && (
          <span>
            同期可比 <b>{coverage}</b>
          </span>
        )}
      </div>
      {visible && (
        <>
          <div className={css.bands} role="group" aria-label="按涨跌幅筛选入选股">
            {ticks.map((tick, i) => (
              <button
                key={tick}
                aria-label={read(i)}
                aria-pressed={picked === i}
                data-active={active === i}
                onFocus={() => setHovered(i)}
                onBlur={() => setHovered(null)}
                onPointerEnter={() => setHovered(i)}
                onPointerLeave={() => setHovered(null)}
                onClick={() => choose(i === picked ? null : i - 4)}
              >
                <span>
                  {base[i] > 0 && <i className={css.reference} style={{ height: y(base[i]) }} />}
                  {obs[i] > 0 && <i style={{ height: y(obs[i]) }} />}
                </span>
                <b>{tick}</b>
              </button>
            ))}
          </div>
          <p className="font-mono-num">
            {active != null ? read(active) : "按各组占比对比，点选一档查看入选股"}
          </p>
        </>
      )}
    </div>
  );
}

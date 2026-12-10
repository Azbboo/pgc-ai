"use client";

import { useState } from "react";
import { motion, useReducedMotion } from "motion/react";

/** Animated pulse sparkline embedded in the Main Workstation Bento card. */
export function MiniPulseWaveWidget() {
  const reduced = useReducedMotion();
  return (
    <div className="mt-3 rounded-lg border border-hairline/80 bg-app/60 px-3 py-2">
      <div className="mb-1 flex items-center justify-between text-[10px] text-ink2">
        <span>盘中量比归一监测</span>
        <span className="font-mono-num font-semibold text-up">量比 2.34倍 · 触发提醒</span>
      </div>
      <svg viewBox="0 0 240 44" className="h-10 w-full" aria-hidden="true">
        <defs>
          <linearGradient id="pgcMiniWaveFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="rgb(var(--optic-rgb))" stopOpacity="0.28" />
            <stop offset="100%" stopColor="rgb(var(--optic-rgb))" stopOpacity="0" />
          </linearGradient>
        </defs>
        <path
          d="M4 32 L28 30 L52 33 L76 26 L100 28 L124 19 L148 21 L172 13 L196 16 L220 8 L236 10 L236 42 L4 42 Z"
          fill="url(#pgcMiniWaveFill)"
        />
        <motion.path
          d="M4 32 L28 30 L52 33 L76 26 L100 28 L124 19 L148 21 L172 13 L196 16 L220 8 L236 10"
          fill="none"
          stroke="rgb(var(--optic-rgb))"
          strokeWidth="1.8"
          strokeLinecap="round"
          initial={reduced ? false : { pathLength: 0 }}
          whileInView={{ pathLength: 1 }}
          viewport={{ once: true, amount: 0.4 }}
          transition={{ duration: 1.1, ease: "easeOut" }}
        />
        <motion.circle
          cx="220"
          cy="8"
          r="3.2"
          fill="rgb(var(--up-rgb))"
          animate={reduced ? undefined : { scale: [1, 1.45, 1], opacity: [0.8, 1, 0.8] }}
          transition={{ repeat: Infinity, duration: 2.2, ease: "easeInOut" }}
        />
      </svg>
    </div>
  );
}

/** Animated dual-tranche split-TP bar embedded in the 11-Strategy Arena card. */
export function MiniSplitTpWidget() {
  const reduced = useReducedMotion();
  return (
    <div className="mt-3 space-y-1.5 rounded-lg border border-hairline/80 bg-app/60 p-2.5 text-[10px]">
      <div className="flex items-center justify-between text-ink2">
        <span>多日分批止盈模型</span>
        <span className="font-mono-num text-gold">半仓锁利 + 半仓移动</span>
      </div>
      <div className="grid grid-cols-2 gap-1.5">
        <div className="rounded bg-subtle/70 p-1.5">
          <div className="flex justify-between text-ink2">
            <span>第一目标 50%</span>
            <span className="font-mono-num font-bold text-up">+10%</span>
          </div>
          <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-panel">
            <motion.div
              initial={reduced ? false : { width: "0%" }}
              whileInView={{ width: "86%" }}
              viewport={{ once: true, amount: 0.5 }}
              transition={{ type: "spring", stiffness: 120, damping: 20 }}
              className="h-full rounded-full bg-up"
            />
          </div>
        </div>
        <div className="rounded bg-subtle/70 p-1.5">
          <div className="flex justify-between text-ink2">
            <span>余仓保本防守</span>
            <span className="font-mono-num font-bold text-optic">5/10日线</span>
          </div>
          <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-panel">
            <motion.div
              initial={reduced ? false : { width: "0%" }}
              whileInView={{ width: "72%" }}
              viewport={{ once: true, amount: 0.5 }}
              transition={{ type: "spring", stiffness: 120, damping: 20, delay: 0.15 }}
              className="h-full rounded-full bg-optic"
            />
          </div>
        </div>
      </div>
    </div>
  );
}

/** Animated 10-day / 30-day anomaly dual red-line meter. */
export function MiniAnomalyRulerWidget() {
  const reduced = useReducedMotion();
  return (
    <div className="mt-3 space-y-1.5 rounded-lg border border-hairline/80 bg-app/60 p-2.5 text-[10px]">
      <div className="font-mono-num flex justify-between text-ink2">
        <span>10日红线 68%</span>
        <span className="text-gold">次日上限 +6.4%</span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-panel">
        <motion.div
          initial={reduced ? false : { width: "0%" }}
          whileInView={{ width: "68%" }}
          viewport={{ once: true, amount: 0.4 }}
          transition={{ type: "spring", stiffness: 120, damping: 20 }}
          className="h-full rounded-full bg-gradient-to-r from-optic via-gold to-up"
        />
      </div>
    </div>
  );
}

/** Animated hot-money seat winrate bars. */
export function MiniSeatWinrateWidget() {
  const reduced = useReducedMotion();
  const rows = [
    { label: "一线主买游资", pct: 78, cls: "bg-up" },
    { label: "新生代协同席", pct: 69, cls: "bg-optic" },
  ];
  return (
    <div className="mt-3 space-y-1.5 rounded-lg border border-hairline/80 bg-app/60 p-2.5 text-[10px]">
      {rows.map((r, i) => (
        <div key={r.label} className="space-y-1">
          <div className="flex justify-between text-ink2">
            <span>{r.label}</span>
            <span className="font-mono-num font-semibold text-ink1">{r.pct}% 胜率</span>
          </div>
          <div className="h-1.5 overflow-hidden rounded-full bg-panel">
            <motion.div
              initial={reduced ? false : { width: "0%" }}
              whileInView={{ width: `${r.pct}%` }}
              viewport={{ once: true, amount: 0.4 }}
              transition={{ type: "spring", stiffness: 130, damping: 20, delay: i * 0.1 }}
              className={`h-full rounded-full ${r.cls}`}
            />
          </div>
        </div>
      ))}
    </div>
  );
}

/** Interactive Pure-SVG US Options GEX Gamma Wall Distribution Chart. */
const GEX_BARS = [
  { strike: "$130", val: -34, note: "负 Gamma 波动加速区（跌破易放大回撤）" },
  { strike: "$135", val: -18, note: "轻度负敞口缓冲带" },
  { strike: "$140", val: 42, note: "Put 支撑墙位（下沿买盘承接）" },
  { strike: "$145", val: 68, note: "Max Pain 最大痛点 · 现价锚点附近" },
  { strike: "$150", val: 92, note: "Call 正 Gamma 核心墙位（上沿压制吸震）" },
  { strike: "$155", val: 48, note: "次级看涨期权密集区" },
] as const;

export function UsOptionsGexChartWidget() {
  const reduced = useReducedMotion();
  const [focusIdx, setFocusIdx] = useState(4);
  const focused = GEX_BARS[focusIdx] ?? GEX_BARS[4];

  return (
    <div className="rounded-xl border border-hairline bg-app/65 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
        <span className="font-bold text-ink1">GEX 做市商敞口墙位分布（示范）</span>
        <span className="font-mono-num text-[10.5px] text-optic">
          {focused.strike} · {focused.val >= 0 ? `正敞口 +${focused.val}` : `负敞口 ${focused.val}`}
        </span>
      </div>

      <div className="mt-3 grid grid-cols-6 items-end gap-2 pt-2">
        {GEX_BARS.map((bar, idx) => {
          const isPos = bar.val >= 0;
          const heightPx = Math.max(16, Math.round((Math.abs(bar.val) / 100) * 68));
          const selected = idx === focusIdx;
          return (
            <button
              key={bar.strike}
              type="button"
              onMouseEnter={() => setFocusIdx(idx)}
              onFocus={() => setFocusIdx(idx)}
              onClick={() => setFocusIdx(idx)}
              className="group flex flex-col items-center gap-1.5 outline-none"
            >
              <div className="flex h-[74px] w-full items-end justify-center">
                <motion.div
                  initial={reduced ? false : { height: 6 }}
                  whileInView={{ height: heightPx }}
                  viewport={{ once: true, amount: 0.4 }}
                  transition={{ type: "spring", stiffness: 150, damping: 18, delay: idx * 0.06 }}
                  className={`w-full max-w-[34px] rounded-t-md border transition-all ${
                    isPos
                      ? selected
                        ? "border-up bg-up/65 shadow-sm"
                        : "border-up/40 bg-up/30 group-hover:bg-up/50"
                      : selected
                      ? "border-down bg-down/65 shadow-sm"
                      : "border-down/40 bg-down/30 group-hover:bg-down/50"
                  }`}
                />
              </div>
              <span
                className={`font-mono-num text-[10px] ${
                  selected ? "font-bold text-ink1" : "text-ink2"
                }`}
              >
                {bar.strike}
              </span>
            </button>
          );
        })}
      </div>

      <div className="mt-2.5 rounded-md border border-hairline/70 bg-subtle/50 px-2.5 py-1.5 text-[10.5px] text-ink2">
        <span className="font-semibold text-ink1">{focused.strike} 释义：</span>
        {focused.note}
      </div>
    </div>
  );
}

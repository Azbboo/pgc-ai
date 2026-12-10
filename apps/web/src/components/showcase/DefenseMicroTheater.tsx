"use client";

import { useEffect, useId, useState } from "react";
import { motion, useReducedMotion } from "motion/react";
import { RotateCcw, TrendingUp } from "lucide-react";

const CANDLES = [
  { x: 26, o: 146, c: 140, h: 135, l: 152, vol: 18 },
  { x: 52, o: 140, c: 143, h: 136, l: 148, vol: 14 },
  { x: 78, o: 143, c: 134, h: 129, l: 146, vol: 22 },
  { x: 104, o: 134, c: 102, h: 102, l: 136, vol: 52, highlight: "burst" },
  { x: 130, o: 106, c: 112, h: 99, l: 117, vol: 32 },
  { x: 156, o: 112, c: 115, h: 108, l: 121, vol: 20, highlight: "dip" },
  { x: 182, o: 114, c: 100, h: 96, l: 116, vol: 34 },
  { x: 208, o: 100, c: 86, h: 82, l: 103, vol: 42 },
  { x: 234, o: 86, c: 71, h: 67, l: 89, vol: 46, highlight: "tp" },
  { x: 260, o: 72, c: 76, h: 66, l: 81, vol: 26 },
  { x: 286, o: 75, c: 58, h: 53, l: 78, vol: 48 },
  { x: 312, o: 58, c: 48, h: 44, l: 61, vol: 44 },
];

const MA5_LINE =
  "26,142 52,141 78,137 104,120 130,115 156,113 182,107 208,97 234,85 260,78 286,69 312,59";
const MA10_LINE =
  "26,147 52,146 78,143 104,132 130,126 156,123 182,118 208,111 234,102 260,94 286,86 312,77";

export function DefenseMicroTheater() {
  const reduced = useReducedMotion();
  const gradientId = useId();
  const [replaySeed, setReplaySeed] = useState(0);
  const [stage, setStage] = useState<"dip" | "tp" | "breakeven">(reduced ? "breakeven" : "dip");

  useEffect(() => {
    if (reduced) {
      setStage("breakeven");
      return;
    }
    setStage("dip");
    const t1 = window.setTimeout(() => setStage("tp"), 1550);
    const t2 = window.setTimeout(() => setStage("breakeven"), 2650);
    return () => {
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, [replaySeed, reduced]);

  const tpHit = stage === "tp" || stage === "breakeven";
  const raised = stage === "breakeven";

  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2 text-[11px]">
        <div className="flex items-center gap-2">
          <TrendingUp className="h-3.5 w-3.5 text-up" />
          <span className="font-bold text-ink1">研选作战池 · 分批止盈与防守上移演播</span>
        </div>
        <div className="flex items-center gap-1.5">
          <motion.span
            key={stage}
            initial={{ opacity: 0, scale: 0.94 }}
            animate={{ opacity: 1, scale: 1 }}
            className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${
              raised
                ? "border-optic/50 bg-optic/15 text-optic"
                : tpHit
                ? "border-up/50 bg-up/15 text-up"
                : "border-gold/50 bg-gold/15 text-gold"
            }`}
          >
            {raised
              ? "余仓防守已上移保本位"
              : tpHit
              ? "触达 +10% 锁半仓止盈"
              : "缩量回踩触发买点"}
          </motion.span>
          <button
            type="button"
            onClick={() => setReplaySeed((s) => s + 1)}
            title="重播分批止盈与防守上移演播"
            className="inline-flex items-center gap-1 rounded border border-hairline bg-subtle/80 px-1.5 py-0.5 text-[10px] text-ink2 transition-colors hover:border-optic/50 hover:text-ink1"
          >
            <RotateCcw className="h-2.5 w-2.5" />
            重播
          </button>
        </div>
      </div>

      <svg
        key={replaySeed}
        viewBox="0 0 340 185"
        className="h-[158px] w-full select-none"
        role="img"
        aria-label="分批止盈与双层结构防守动态演播走势"
      >
        <defs>
          <linearGradient id={gradientId} x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="rgb(var(--gold-rgb))" stopOpacity="0.06" />
            <stop offset="50%" stopColor="rgb(var(--gold-rgb))" stopOpacity="0.24" />
            <stop offset="100%" stopColor="rgb(var(--gold-rgb))" stopOpacity="0.06" />
          </linearGradient>
        </defs>

        {[36, 72, 108, 144].map((y) => (
          <line
            key={y}
            x1="8"
            y1={y}
            x2="332"
            y2={y}
            stroke="currentColor"
            className="text-ink2/10"
            strokeWidth="1"
            strokeDasharray="3 4"
          />
        ))}

        {/* Split TP Target Line */}
        <motion.g
          initial={{ opacity: 0.35 }}
          animate={{ opacity: tpHit ? 1 : 0.45 }}
          transition={{ duration: 0.35 }}
        >
          <line
            x1="150"
            y1="71"
            x2="332"
            y2="71"
            stroke="rgb(var(--up-rgb))"
            strokeWidth={tpHit ? 1.5 : 1}
            strokeDasharray="4 3"
          />
          <text x="330" y="66" textAnchor="end" fill="rgb(var(--up-rgb))" fontSize="8.5" fontWeight="700">
            {tpHit ? "✓ 已触达分批止盈 +10%（锁半仓）" : "分批止盈目标 +10%"}
          </text>
        </motion.g>

        {/* Gold Low-Buy Zone */}
        <rect x="122" y="108" width="64" height="16" rx="3" fill={`url(#${gradientId})`} />

        {/* Dynamic Defense Line: smoothly rises from structural stop (124) to breakeven floor (109) */}
        <motion.g
          initial={{ y: 0 }}
          animate={{ y: raised ? -15 : 0 }}
          transition={{ type: "spring", stiffness: 120, damping: 18 }}
        >
          <line
            x1="122"
            y1="124"
            x2="332"
            y2="124"
            stroke={raised ? "rgb(var(--optic-rgb))" : "rgb(var(--gold-rgb))"}
            strokeWidth="1.5"
            strokeDasharray="4 3"
          />
          <text
            x="330"
            y="134"
            textAnchor="end"
            fill={raised ? "rgb(var(--optic-rgb))" : "rgb(var(--gold-rgb))"}
            fontSize="8.5"
            fontWeight="700"
          >
            {raised ? "↑ 防守已上移至保本位（余仓博弈主升）" : "收盘结构防守（防盘中假洗出）"}
          </text>
        </motion.g>

        <polyline fill="none" stroke="rgb(var(--gold-rgb))" strokeWidth="1.35" points={MA10_LINE} opacity="0.85" />
        <polyline fill="none" stroke="rgb(var(--optic-rgb))" strokeWidth="1.65" points={MA5_LINE} />

        {CANDLES.map((k, i) => {
          const isUp = k.c <= k.o;
          const fill = isUp ? "rgb(var(--up-rgb))" : "rgb(var(--down-rgb))";
          const top = Math.min(k.o, k.c);
          const h = Math.max(3, Math.abs(k.c - k.o));
          const vh = Math.round(k.vol * 0.45);
          return (
            <motion.g
              key={i}
              initial={reduced ? false : { opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.28, delay: reduced ? 0 : i * 0.14 }}
            >
              <line x1={k.x} y1={k.h} x2={k.x} y2={k.l} stroke={fill} strokeWidth="1.35" />
              <rect x={k.x - 4.5} y={top} width="9" height={h} rx="1.2" fill={fill} />
              <rect
                x={k.x - 4}
                y={180 - vh}
                width="8"
                height={vh}
                rx="1"
                fill={k.highlight === "dip" ? "rgb(var(--gold-rgb))" : fill}
                fillOpacity={k.highlight === "dip" ? "0.85" : "0.38"}
              />
            </motion.g>
          );
        })}
      </svg>

      <div className="grid grid-cols-3 gap-2 text-[10.5px]">
        <div className="rounded-lg border border-hairline/80 bg-subtle/45 px-2.5 py-1.5">
          <div className="text-ink2">第一分批目标</div>
          <div className="font-mono-num mt-0.5 font-bold text-up">+8% ~ +10% 锁半仓</div>
        </div>
        <div className="rounded-lg border border-hairline/80 bg-subtle/45 px-2.5 py-1.5">
          <div className="text-ink2">结构防守机制</div>
          <div className="font-mono-num mt-0.5 font-bold text-gold">收盘确认 + 保本上移</div>
        </div>
        <div className="rounded-lg border border-hairline/80 bg-subtle/45 px-2.5 py-1.5">
          <div className="text-ink2">状态自动流转</div>
          <div className="font-mono-num mt-0.5 font-bold text-optic">观察 → 触发 → 持仓</div>
        </div>
      </div>
    </div>
  );
}

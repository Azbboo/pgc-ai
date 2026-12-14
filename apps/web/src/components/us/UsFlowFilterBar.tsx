"use client";

import { RotateCcw } from "lucide-react";
import type { UsFlowSentimentFilter, UsFlowTagFilter } from "@/lib/usLabHelpers";
import { OptionTermTooltip } from "./OptionTermTooltip";

const MIN_PREMIUM_OPTIONS = [
  { value: 0, label: "全部权利金" },
  { value: 50_000, label: "$5万+" },
  { value: 100_000, label: "$10万+" },
  { value: 500_000, label: "$50万+" },
  { value: 1_000_000, label: "$100万+" },
];

const FLOW_TAG_OPTIONS: Array<{ id: UsFlowTagFilter; label: string }> = [
  { id: "ALL", label: "全部类型" },
  { id: "SWEEP", label: "Sweep" },
  { id: "BLOCK", label: "Block" },
  { id: "UNUSUAL_VOL", label: "异常放量" },
  { id: "SNAPSHOT_SPIKE", label: "快照脉冲" },
];

interface UsFlowFilterBarProps {
  reset: () => void;
  filtered: boolean;
  underlying: string;
  setUnderlying: (val: string) => void;
  universeSymbols: string[];
  minPremium: number;
  setMinPremium: (val: number) => void;
  sentiment: UsFlowSentimentFilter;
  setSentiment: (val: UsFlowSentimentFilter) => void;
  minDteInput: string;
  setMinDteInput: (val: string) => void;
  maxDteInput: string;
  setMaxDteInput: (val: string) => void;
  volGtOiOnly: boolean;
  setVolGtOiOnly: (updater: (v: boolean) => boolean) => void;
  flowTag: UsFlowTagFilter;
  setFlowTag: (val: UsFlowTagFilter) => void;
}

export function UsFlowFilterBar({
  reset,
  filtered,
  underlying,
  setUnderlying,
  universeSymbols,
  minPremium,
  setMinPremium,
  sentiment,
  setSentiment,
  minDteInput,
  setMinDteInput,
  maxDteInput,
  setMaxDteInput,
  volGtOiOnly,
  setVolGtOiOnly,
  flowTag,
  setFlowTag,
}: UsFlowFilterBarProps) {
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-1.5 rounded-md border border-hairline bg-panel px-2.5 py-1.5 [&_select]:h-8 [&_input]:h-8">
      <label className="flex items-center gap-1.5 text-ink2">
        <span className="sr-only">标的</span>
        <select
          aria-label="标的筛选"
          value={underlying}
          onChange={(e) => setUnderlying(e.target.value)}
          className="font-mono-num rounded-[4px] border border-hairline bg-rail px-2 py-1 text-xs text-ink1 outline-none focus:border-optic"
        >
          <option value="ALL">全部标的</option>
          {universeSymbols.map((sym) => (
            <option key={sym} value={sym}>
              {sym}
            </option>
          ))}
        </select>
      </label>

      <label className="flex items-center gap-1.5 text-ink2">
        <span className="sr-only">最小权利金</span>
        <select
          aria-label="最小权利金筛选"
          value={String(minPremium)}
          onChange={(e) => setMinPremium(Number(e.target.value) || 0)}
          className="font-mono-num rounded-[4px] border border-hairline bg-rail px-2 py-1 text-xs text-ink1 outline-none focus:border-optic"
        >
          {MIN_PREMIUM_OPTIONS.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>
      </label>

      <label className="flex items-center gap-1.5 text-ink2">
        <span className="sr-only">方向</span>
        <select
          aria-label="方向情绪筛选"
          value={sentiment}
          onChange={(e) => setSentiment(e.target.value as UsFlowSentimentFilter)}
          className="rounded-[4px] border border-hairline bg-rail px-2 py-1 text-xs text-ink1 outline-none focus:border-optic"
        >
          <option value="ALL">全部方向</option>
          <option value="BULLISH">看涨</option>
          <option value="BEARISH">看跌</option>
          <option value="NEUTRAL">中性或待核</option>
        </select>
      </label>

      <div className="flex flex-wrap items-center gap-1 text-ink2">
        <span>
          <OptionTermTooltip term="DTE" />
        </span>
        <input
          type="number"
          min={0}
          step={1}
          value={minDteInput}
          onChange={(e) => setMinDteInput(e.target.value)}
          placeholder="最小"
          aria-label="最小剩余天数"
          className="font-mono-num w-14 rounded-[4px] border border-hairline bg-rail px-1.5 py-1 text-xs text-ink1 outline-none focus:border-optic"
        />
        <span>-</span>
        <input
          type="number"
          min={0}
          step={1}
          value={maxDteInput}
          onChange={(e) => setMaxDteInput(e.target.value)}
          placeholder="最大"
          aria-label="最大剩余天数"
          className="font-mono-num w-14 rounded-[4px] border border-hairline bg-rail px-1.5 py-1 text-xs text-ink1 outline-none focus:border-optic"
        />
        {[
          { min: "", max: "", label: "不限" },
          { min: "0", max: "0", label: "0DTE" },
          { min: "0", max: "7", label: "7日内" },
        ].map(({ min, max, label }) => (
          <button
            key={label}
            type="button"
            aria-pressed={minDteInput === min && maxDteInput === max}
            onClick={() => {
              setMinDteInput(min);
              setMaxDteInput(max);
            }}
            className="h-8 rounded-md px-1.5 hover:bg-subtle hover:text-ink1 aria-pressed:bg-optic/15 aria-pressed:text-optic"
          >
            {label === "0DTE" ? <OptionTermTooltip term="0DTE" /> : label}
          </button>
        ))}
      </div>

      <button
        type="button"
        aria-pressed={volGtOiOnly}
        onClick={() => setVolGtOiOnly((v) => !v)}
        className={`h-8 rounded-md border px-2 font-semibold transition-colors ${
          volGtOiOnly
            ? "border-gold/60 bg-gold/15 text-gold"
            : "border-hairline bg-subtle text-ink2 hover:text-ink1"
        }`}
      >
        <OptionTermTooltip term="Vol" /> &gt; <OptionTermTooltip term="OI" />
      </button>

      <div className="flex flex-wrap items-center gap-1 max-sm:order-last">
        {FLOW_TAG_OPTIONS.map((tag) => (
          <button
            key={tag.id}
            type="button"
            aria-pressed={flowTag === tag.id}
            onClick={() => setFlowTag(tag.id)}
            className={`h-8 rounded-md px-2 font-medium transition-colors ${
              flowTag === tag.id
                ? "bg-optic/15 font-semibold text-optic"
                : "text-ink2 hover:text-ink1"
            }`}
          >
            {tag.id === "SWEEP" || tag.id === "BLOCK" ? <OptionTermTooltip term={tag.label} /> : tag.label}
          </button>
        ))}
      </div>
      <button type="button" disabled={!filtered} onClick={reset}
        className="ml-auto inline-flex h-8 items-center gap-1.5 rounded-md px-2 text-optic hover:bg-optic/10 disabled:text-ink2 disabled:opacity-50">
        <RotateCcw size={14} /> 重置
      </button>
    </div>
  );
}

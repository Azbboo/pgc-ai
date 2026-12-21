"use client";

import { levelConflict } from "@/lib/researchPoolLevels";

import { useState } from "react";
import { ChevronDown, Crosshair } from "lucide-react";
import { fmtPrice } from "@/lib/formatters";
import { payoff } from "@/lib/riskScenario";
import { useTerminalStore } from "@/stores/useTerminalStore";

interface PriceRulerBarProps {
  price: number;
  stopPrice: number;
  strikeLow: number;
  strikeHigh: number;
  targetPrice: number;
  ma5?: number;
  ma10?: number;
  peakChip?: number;
  compact?: boolean;
  priceLabel?: string;
  symbol?: string;
  name?: string;
  poolId?: string;
  basis?: string;
}

function valid(p?: number): p is number {
  return p !== undefined && Number.isFinite(p) && p > 0;
}

export function PriceRulerBar({
  price,
  stopPrice,
  strikeLow,
  strikeHigh,
  targetPrice,
  ma5,
  ma10,
  peakChip,
  compact = false,
  priceLabel = "现价",
  symbol,
  name,
  poolId,
  basis,
}: PriceRulerBarProps) {
  const [show, setShow] = useState(false);
  const sync = useTerminalStore((s) => s.syncPriceRulerToSandbox);
  const prices = [price, stopPrice, strikeLow, strikeHigh, targetPrice];
  if (!prices.every(valid) || strikeHigh < strikeLow)
    return <p className="p-2 text-xs text-ink2">关键价位待补齐</p>;
  const lines = { trig: strikeHigh, stop: stopPrice, target: targetPrice };
  const conflict = levelConflict(strikeLow, strikeHigh, stopPrice, targetPrice);
  const stats = conflict ? null : payoff(lines);
  const band = strikeLow !== strikeHigh;
  const reference = band ? "区间上沿" : "观察价";
  const positions = [...prices, ma5, ma10, peakChip].filter(valid);
  const min = Math.min(...positions);
  const span = Math.max(Math.max(...positions) - min, 0.01);
  const point = (v: number) => 5 + (90 * (v - min)) / span;
  const interval = (from: number, to: number) => ({
    left: point(from) + "%",
    width: Math.max(0, point(to) - point(from)) + "%",
  });
  const status =
    conflict ||
    (price <= stopPrice
      ? "已到防守价"
      : price >= targetPrice
        ? "已达目标价"
        : price <= stopPrice * 1.01
          ? "接近防守价"
          : price >= strikeLow && price <= strikeHigh
            ? band
              ? "已进入区间"
              : "已到观察价"
            : price > strikeHigh
              ? "高于" + reference + " " + (((price - strikeHigh) * 100) / strikeHigh).toFixed(1) + "%"
              : "低于" +
                (band ? "区间下沿" : "观察价") +
                " " +
                (((strikeLow - price) * 100) / strikeLow).toFixed(1) +
                "%");
  const pricesText = (n?: number) => (valid(n) ? fmtPrice(n) : "—");
  return (
    <div className={compact ? "space-y-1" : "space-y-1.5 rounded-subtle bg-rail/70 px-3 py-2.5"}>
      <div className="flex flex-wrap items-center justify-between gap-1 text-[11px]">
        <button
          type="button"
          className="flex min-h-7 flex-wrap items-center gap-1.5 text-ink2 hover:text-ink1 max-sm:min-h-9"
          onClick={() => setShow(!show)}
          aria-expanded={show}
          aria-label={"盈亏比计算明细" + (name ? " · " + name : "")}
        >
          {stats ? (
            <>
              {reference}盈亏比 <b className="font-mono-num text-ink1">{stats.ratio.toFixed(2)}:1</b>
            </>
          ) : (
            "查看价格依据"
          )}
          <ChevronDown size={13} className={show ? "rotate-180" : ""} />
        </button>
        {symbol && stats && (
          <button
            type="button"
            className="inline-flex min-h-7 items-center gap-1 rounded-lg bg-optic/10 px-2 text-optic hover:bg-optic/20 max-sm:min-h-9"
            onClick={(e) => {
              e.stopPropagation();
              sync(symbol, { ...lines, name, poolId });
            }}
          >
            <Crosshair size={13} />
            带入沙盘
          </button>
        )}
      </div>
      <div className="relative mx-1 h-5 select-none" aria-hidden="true">
        <div className="absolute inset-x-0 top-2.5 h-1.5 rounded-full bg-subtle" />
        <div
          className="absolute top-2.5 h-1.5 rounded-full bg-down/30"
          style={interval(stopPrice, strikeLow)}
        />
        <div
          className="absolute top-2.5 h-1.5 rounded-full bg-up/30"
          style={interval(strikeHigh, targetPrice)}
        />
        {[ma5, ma10].map(
          (v, i) =>
            valid(v) && (
              <span
                key={i}
                className="absolute top-1.5 h-3.5 w-px bg-optic/80"
                style={{ left: point(v) + "%" }}
              />
            )
        )}
        <div
          className="absolute top-2 h-2.5 min-w-[2px] rounded bg-gold/45 ring-1 ring-gold/80"
          style={interval(strikeLow, strikeHigh)}
        />
        {valid(peakChip) && (
          <span
            className="absolute top-[9px] size-2 -translate-x-1/2 rotate-45 rounded-sm bg-purpleWarn ring-1 ring-panel"
            style={{ left: point(peakChip) + "%" }}
          />
        )}
        <span
          className="absolute top-2 size-2.5 -translate-x-1/2 rounded-full bg-down ring-1 ring-panel"
          style={{ left: point(stopPrice) + "%" }}
        />
        <span
          className="absolute top-2 size-2.5 -translate-x-1/2 rounded-full bg-up ring-1 ring-panel"
          style={{ left: point(targetPrice) + "%" }}
        />
        <span
          className="absolute top-0 flex -translate-x-1/2 flex-col items-center"
          style={{ left: point(price) + "%" }}
        >
          <i className="size-2 rounded-full bg-ink1 ring-2 ring-optic" />
          <i className="h-3 w-0.5 bg-optic" />
        </span>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1 text-[11px] leading-5">
        <span className="text-down">
          防守 <b className="font-mono-num">{fmtPrice(stopPrice)}</b>
        </span>
        <span className="text-gold">
          {band ? "观察区" : "观察价"}{" "}
          <b className="font-mono-num">
            {band && fmtPrice(strikeLow) + "–"}
            {fmtPrice(strikeHigh)}
          </b>
        </span>
        <span className="text-up">
          目标 <b className="font-mono-num">{fmtPrice(targetPrice)}</b>
        </span>
      </div>
      <div className="flex flex-wrap justify-between gap-x-2 text-[11px] text-ink2">
        <span>
          {priceLabel} <span className="font-mono-num text-ink1">{fmtPrice(price)}</span>
        </span>
        <span
          className={
            "font-mono-num " +
            (conflict
              ? "text-gold"
              : price <= stopPrice
                ? "text-down"
                : price >= targetPrice
                  ? "text-up"
                  : "")
          }
        >
          {status}
        </span>
      </div>
      {show && (
        <div className="grid gap-1.5 rounded-xl bg-subtle p-2.5 text-[11px] leading-5 text-ink2">
          {basis && <p>{basis}</p>}
          {stats ? (
            <p>
              按{reference} <b className="font-mono-num text-ink1">{fmtPrice(strikeHigh)}</b>{" "}
              试算，每股目标差额
              <b className="font-mono-num text-up"> {fmtPrice(stats.reward / 100)}</b> 元，防守差额
              <b className="font-mono-num text-down"> {fmtPrice(stats.risk / 100)}</b> 元。未计费用和滑点。
            </p>
          ) : (
            <p>请核对防守价、观察区间和目标价，暂不计算盈亏比。</p>
          )}
          <div className="font-mono-num flex flex-wrap justify-between gap-1">
            <span>五日线 {pricesText(ma5)}</span>
            <span>十日线 {pricesText(ma10)}</span>
            <span className="text-purpleWarn">筹码峰 {pricesText(peakChip)}</span>
          </div>
        </div>
      )}
    </div>
  );
}

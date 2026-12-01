"use client";

import { useState } from "react";
import { Crosshair } from "lucide-react";
import { fmtPrice, safeDiv } from "@/lib/formatters";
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
  /** Optional stock info — enables one-click sync into Center Risk Sandbox. */
  symbol?: string;
  name?: string;
}

/** Interactive Horizontal Price Position Ruler with Dark-Glass Breakdown HUD & One-Click Risk Sandbox Sync. */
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
  symbol,
  name,
}: PriceRulerBarProps) {
  const [hovered, setHovered] = useState(false);
  const syncPriceRulerToSandbox = useTerminalStore((s) => s.syncPriceRulerToSandbox);

  const validPrices = [
    price,
    stopPrice,
    strikeLow,
    strikeHigh,
    targetPrice,
    ma5 ?? 0,
    ma10 ?? 0,
    peakChip ?? 0,
  ].filter((v) => Number.isFinite(v) && v > 0);
  if (validPrices.length < 2 || price <= 0) return null;

  const rawMin = Math.min(...validPrices);
  const rawMax = Math.max(...validPrices);
  const span = Math.max(rawMax - rawMin, price * 0.04, 0.01);
  const minV = rawMin - span * 0.08;
  const maxV = rawMax + span * 0.08;
  const range = Math.max(maxV - minV, 0.01);

  const pct = (v: number) => Math.max(2, Math.min(98, safeDiv(v - minV, range, 0.5) * 100));

  const xStop = pct(stopPrice > 0 ? stopPrice : rawMin);
  const xLow = pct(strikeLow > 0 ? strikeLow : price * 0.97);
  const xHigh = pct(strikeHigh > 0 ? strikeHigh : price * 1.01);
  const xCur = pct(price);
  const xTarget = pct(targetPrice > 0 ? targetPrice : rawMax);
  const xChip = peakChip && peakChip > 0 ? pct(peakChip) : null;
  const xMa5 = ma5 && ma5 > 0 ? pct(ma5) : null;

  const sweetLeft = Math.min(xLow, xHigh);
  const sweetWidth = Math.max(4, Math.abs(xHigh - xLow));

  const distToSweet = strikeHigh > 0 ? safeDiv(price - strikeHigh, strikeHigh, 0) * 100 : 0;
  const distToStop = stopPrice > 0 ? safeDiv(price - stopPrice, stopPrice, 0) * 100 : 0;
  const upsidePct = targetPrice > 0 ? safeDiv(targetPrice - price, price, 0) * 100 : 0;
  const downsidePct = stopPrice > 0 ? safeDiv(price - stopPrice, price, 0) * 100 : 0;
  const rrRatio = downsidePct > 0.1 && upsidePct > 0 ? safeDiv(upsidePct, downsidePct, 0) : 0;

  let statusText = "观察区间";
  let statusCls = "text-ink2";
  if (stopPrice > 0 && price <= stopPrice * 1.01) {
    statusText = "逼近止损红线";
    statusCls = "text-down font-bold";
  } else if (strikeLow > 0 && strikeHigh > 0 && price >= strikeLow * 0.995 && price <= strikeHigh * 1.008) {
    statusText = "落入低吸甜区";
    statusCls = "text-gold font-bold";
  } else if (distToSweet > 4.5) {
    statusText = `高于低吸带 +${distToSweet.toFixed(1)}%（防追高）`;
    statusCls = "text-purpleWarn font-semibold";
  } else if (distToSweet > 0) {
    statusText = `距低吸带 +${distToSweet.toFixed(1)}%`;
    statusCls = "text-optic";
  } else if (distToStop > 0) {
    statusText = `距止损安全垫 ${distToStop.toFixed(1)}%`;
    statusCls = "text-ink2";
  }

  const handleSyncSandbox = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (!symbol) return;
    syncPriceRulerToSandbox(symbol, {
      trig: strikeHigh > 0 ? strikeHigh : price,
      stop: stopPrice > 0 ? stopPrice : price * 0.94,
      target: targetPrice > 0 ? targetPrice : price * 1.12,
      name,
    });
  };

  return (
    <div
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      className={`group/ruler relative transition-colors ${
        compact
          ? "space-y-1"
          : "space-y-1.5 rounded-md border border-hairline bg-app/75 px-2.5 py-2 hover:border-optic/45"
      }`}
    >
      <div className="flex items-center justify-between gap-2 text-[10px]">
        <div className="flex items-center gap-1.5">
          <span className="font-semibold text-ink2">价位位置标尺</span>
          {rrRatio > 0 && (
            <span
              className={`font-mono-num rounded px-1 py-0.5 text-[9.5px] font-semibold ${
                rrRatio >= 2
                  ? "bg-up/15 text-up"
                  : rrRatio >= 1.2
                  ? "bg-gold/15 text-gold"
                  : "bg-subtle text-ink2"
              }`}
            >
              盈亏比 1:{rrRatio.toFixed(1)}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1.5">
          <span className={`font-mono-num ${statusCls}`}>{statusText}</span>
          {symbol && (
            <button
              type="button"
              onClick={handleSyncSandbox}
              className="inline-flex items-center gap-0.5 rounded border border-optic/35 bg-optic/10 px-1.5 py-0.5 text-[9.5px] font-semibold text-optic transition-colors hover:bg-optic hover:text-slate-950"
            >
              <Crosshair className="h-2.5 w-2.5" />
              带入沙盒
            </button>
          )}
        </div>
      </div>

      <div className="relative h-6 w-full select-none">
        {/* Base rail */}
        <div className="absolute left-0 right-0 top-3 h-1.5 rounded-full bg-subtle" />

        {/* Risk zone (Stop -> Low-Buy) */}
        <div
          className="absolute top-3 h-1.5 rounded-l-full bg-down/30"
          style={{
            left: `${Math.min(xStop, sweetLeft)}%`,
            width: `${Math.max(2, sweetLeft - Math.min(xStop, sweetLeft))}%`,
          }}
        />

        {/* Amber Low-Buy Sweet Zone */}
        <div
          className="absolute top-2.5 h-2.5 rounded bg-gradient-to-r from-gold/50 to-gold/35 ring-1 ring-gold/80"
          style={{ left: `${sweetLeft}%`, width: `${sweetWidth}%` }}
        />

        {/* Upside runway (Sweet High -> Target) */}
        <div
          className="absolute top-3 h-1.5 rounded-r-full bg-up/30"
          style={{
            left: `${sweetLeft + sweetWidth}%`,
            width: `${Math.max(2, xTarget - (sweetLeft + sweetWidth))}%`,
          }}
        />

        {/* MA5 tick */}
        {xMa5 !== null && (
          <div
            className="absolute top-1.5 h-4 w-[1.5px] bg-optic/85"
            style={{ left: `${xMa5}%` }}
          />
        )}

        {/* Chip Peak diamond */}
        {xChip !== null && (
          <div
            className="absolute top-[11px] h-2 w-2 -translate-x-1/2 rotate-45 bg-purpleWarn ring-1 ring-panel"
            style={{ left: `${xChip}%` }}
          />
        )}

        {/* Stop-loss green dot */}
        <div
          className="absolute top-2.5 h-2.5 w-2.5 -translate-x-1/2 rounded-full border border-panel bg-down shadow-sm"
          style={{ left: `${xStop}%` }}
        />

        {/* Target red dot */}
        <div
          className="absolute top-2.5 h-2.5 w-2.5 -translate-x-1/2 rounded-full border border-panel bg-up shadow-sm"
          style={{ left: `${xTarget}%` }}
        />

        {/* Current price needle */}
        <div
          className="absolute top-0.5 flex -translate-x-1/2 flex-col items-center"
          style={{ left: `${xCur}%` }}
        >
          <span className="h-2 w-2 rounded-full bg-ink1 ring-2 ring-optic" />
          <span className="h-3 w-[1.5px] bg-optic" />
        </div>
      </div>

      {/* Crisp bottom coordinate labels */}
      <div className="font-mono-num flex items-center justify-between text-[9.5px] text-ink2">
        <span className="text-down">止损 {fmtPrice(stopPrice)}</span>
        <span className="text-gold">
          低吸 {fmtPrice(strikeLow)}~{fmtPrice(strikeHigh)}
        </span>
        {peakChip && peakChip > 0 ? (
          <span className="hidden text-purpleWarn sm:inline">筹码峰 {fmtPrice(peakChip)}</span>
        ) : null}
        <span className="text-up">目标 {fmtPrice(targetPrice)}</span>
      </div>

      {/* Sleek Dark-Glass Hover Breakdown HUD */}
      {hovered && (
        <div className="pgc-chart-tooltip pgc-pop-in pointer-events-none absolute bottom-full left-0 right-0 z-30 mb-1.5 rounded-lg px-2.5 py-2 text-[10px]">
          <div className="mb-1 flex items-center justify-between border-b border-hairline/70 pb-1">
            <span className="font-bold text-ink1">
              {name ? `${name} · 关键价位明细` : "关键价位明细"}
            </span>
            <span className="font-mono-num font-bold text-optic">现价 {fmtPrice(price)}</span>
          </div>
          <div className="font-mono-num grid grid-cols-2 gap-x-3 gap-y-1">
            <div className="flex items-center justify-between">
              <span className="text-down">纪律止损</span>
              <span className="text-ink1">
                {fmtPrice(stopPrice)}{" "}
                <span className="text-down">(-{Math.max(0, downsidePct).toFixed(1)}%)</span>
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-up">波段目标</span>
              <span className="text-ink1">
                {fmtPrice(targetPrice)}{" "}
                <span className="text-up">(+{Math.max(0, upsidePct).toFixed(1)}%)</span>
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-gold">低吸甜区</span>
              <span className="text-ink1">
                {fmtPrice(strikeLow)}~{fmtPrice(strikeHigh)}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-purpleWarn">筹码/5日线</span>
              <span className="text-ink1">
                {peakChip && peakChip > 0 ? fmtPrice(peakChip) : "—"} /{" "}
                {ma5 && ma5 > 0 ? fmtPrice(ma5) : "—"}
              </span>
            </div>
          </div>
          {symbol && (
            <div className="mt-1 border-t border-hairline/60 pt-1 text-[9.5px] text-ink2">
              点击右上角「带入沙盒」可将止损、低吸与目标一键导入中栏风控试算
            </div>
          )}
        </div>
      )}
    </div>
  );
}

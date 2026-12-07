"use client";

import type { ApiUsLabSimulateResponse } from "@pgc-ai/api-contract";
import { clampDteOffset, clampIvShiftPct, clampSpotShiftPct } from "@/lib/usLabHelpers";
import { fmtGreek, fmtSignedUsd, fmtUsd } from "@/lib/usOptionsHelpers";
import { OptionTermTooltip } from "./OptionTermTooltip";

interface UsLabSlidersAndMetricsProps {
  baseSpot: number;
  spotShiftPct: number;
  setSpotShiftPct: (v: number) => void;
  ivShiftPct: number;
  setIvShiftPct: (v: number) => void;
  dteOffset: number;
  setDteOffset: (v: number) => void;
  maxDte: number;
  simResult: ApiUsLabSimulateResponse | null;
}

export function UsLabSlidersAndMetrics({
  baseSpot,
  spotShiftPct,
  setSpotShiftPct,
  ivShiftPct,
  setIvShiftPct,
  dteOffset,
  setDteOffset,
  maxDte,
  simResult,
}: UsLabSlidersAndMetricsProps) {
  const effectiveSpot = baseSpot * (1 + clampSpotShiftPct(spotShiftPct) / 100);
  const netGreeks = simResult?.aggregate_greeks;

  return (
    <div className="panel-card shrink-0 space-y-2 p-2.5">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <label className="space-y-1">
          <div className="flex justify-between text-[10.5px]">
            <span className="text-ink2">假设标的价格</span>
            <span className="font-mono-num font-bold text-gold">
              {fmtUsd(effectiveSpot)} ({spotShiftPct >= 0 ? "+" : ""}
              {spotShiftPct}%)
            </span>
          </div>
          <input
            type="range"
            min={-30}
            max={30}
            step={1}
            value={spotShiftPct}
            onChange={(e) => setSpotShiftPct(clampSpotShiftPct(Number(e.target.value)))}
            aria-label="假设标的价格偏移"
            className="w-full accent-amber-400"
          />
        </label>

        <label className="space-y-1">
          <div className="flex justify-between text-[10.5px]">
            <span className="text-ink2">
              <OptionTermTooltip term="IV" /> 挤压/扩张
            </span>
            <span className="font-mono-num font-bold text-optic">
              {ivShiftPct >= 0 ? "+" : ""}
              {ivShiftPct}%
            </span>
          </div>
          <input
            type="range"
            min={-50}
            max={50}
            step={5}
            value={ivShiftPct}
            onChange={(e) => setIvShiftPct(clampIvShiftPct(Number(e.target.value)))}
            aria-label="隐含波动率偏移"
            className="w-full accent-sky-400"
          />
        </label>

        <label className="space-y-1">
          <div className="flex justify-between text-[10.5px]">
            <span className="text-ink2">
              经过天数 (T+{dteOffset} / {maxDte}d)
            </span>
            <span className="font-mono-num font-bold text-ink1">T+{dteOffset}</span>
          </div>
          <input
            type="range"
            min={0}
            max={maxDte}
            step={1}
            value={dteOffset}
            onChange={(e) => setDteOffset(clampDteOffset(Number(e.target.value), maxDte))}
            aria-label="模拟推演经过天数"
            className="w-full accent-emerald-400"
          />
        </label>
      </div>

      <div className="grid grid-cols-2 gap-2 border-t border-hairline pt-2 text-[10.5px] sm:grid-cols-6">
        <div>
          <div className="text-ink2">盈亏平衡点</div>
          <div className="font-mono-num font-bold text-purple">
            {simResult?.breakevens?.length
              ? simResult.breakevens.map((b) => fmtUsd(b, 1)).join(" / ")
              : "--"}
          </div>
        </div>
        <div>
          <div className="text-ink2">最大盈利</div>
          <div className="font-mono-num font-bold text-up">
            {simResult?.max_profit != null
              ? fmtSignedUsd(simResult.max_profit, 0)
              : simResult
              ? `无限 (${fmtSignedUsd(simResult.grid_max_profit, 0)})`
              : "--"}
          </div>
        </div>
        <div>
          <div className="text-ink2">最大亏损</div>
          <div className="font-mono-num font-bold text-down">
            {simResult?.max_loss != null
              ? fmtSignedUsd(simResult.max_loss, 0)
              : simResult
              ? fmtSignedUsd(simResult.grid_max_loss, 0)
              : "--"}
          </div>
        </div>
        <div>
          <div className="text-ink2">
            净 <OptionTermTooltip term="Delta" /> / <OptionTermTooltip term="Gamma" />
          </div>
          <div className="font-mono-num font-semibold text-ink1">
            {fmtGreek(netGreeks?.net_delta, 1)} / {fmtGreek(netGreeks?.net_gamma, 2)}
          </div>
        </div>
        <div>
          <div className="text-ink2">
            净 <OptionTermTooltip term="Theta" />
          </div>
          <div className="font-mono-num font-semibold text-gold">
            {fmtSignedUsd(netGreeks?.net_theta, 1)}
          </div>
        </div>
        <div>
          <div className="text-ink2">
            净 <OptionTermTooltip term="Vega" />
          </div>
          <div className="font-mono-num font-semibold text-optic">
            {fmtSignedUsd(netGreeks?.net_vega, 1)}
          </div>
        </div>
      </div>
    </div>
  );
}

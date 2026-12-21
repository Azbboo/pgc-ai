"use client";

import { RotateCcw, SlidersHorizontal } from "lucide-react";
import type { ApiUsLabSimulateResponse } from "@pgc-ai/api-contract";
import { clampDteOffset, clampIvShiftPct, clampSpotShiftPct } from "@/lib/usLabHelpers";
import { fmtGreek, fmtSignedUsd, fmtUsd } from "@/lib/usOptionsHelpers";
import { OptionTermTooltip } from "./OptionTermTooltip";

interface UsLabSlidersAndMetricsProps {
  mixed: boolean;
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
  mixed,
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
    <div className="shrink-0 space-y-3 px-4 py-3">
      <div className="flex items-center justify-between">
        <h2 className="flex items-center gap-2 text-sm font-semibold">
          <SlidersHorizontal size={16} className="text-optic" /> 情景推演
        </h2>
        <button
          type="button"
          disabled={!spotShiftPct && !ivShiftPct && !dteOffset}
          onClick={() => {
            setSpotShiftPct(0);
            setIvShiftPct(0);
            setDteOffset(0);
          }}
          className="inline-flex h-7 items-center gap-1.5 rounded-subtle px-2 text-optic enabled:hover:bg-optic/10 disabled:text-ink2"
        >
          <RotateCcw size={13} /> 还原假设
        </button>
      </div>
      <div className="grid grid-cols-1 gap-x-6 gap-y-2 sm:grid-cols-3">
        <label className="space-y-1">
          <div className="flex flex-wrap justify-between gap-1 text-xs">
            <span className="text-ink2">标的价格</span>
            <span className="font-mono-num font-bold text-gold">
              {effectiveSpot > 0 ? fmtUsd(effectiveSpot) : "待填写"} ({spotShiftPct >= 0 ? "+" : ""}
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
            className="w-full cursor-pointer accent-optic"
          />
        </label>

        <label className="space-y-1">
          <div className="flex flex-wrap justify-between gap-1 text-xs">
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
            className="w-full cursor-pointer accent-optic"
          />
        </label>

        <label className="space-y-1">
          <div className="flex flex-wrap justify-between gap-1 text-xs">
            <span className="text-ink2">经过天数</span>
            <span className="font-mono-num font-bold text-ink1">
              T+{dteOffset} / {maxDte} 天
            </span>
          </div>
          <input
            type="range"
            min={0}
            max={maxDte}
            disabled={maxDte === 0}
            step={1}
            value={dteOffset}
            onChange={(e) => setDteOffset(clampDteOffset(Number(e.target.value), maxDte))}
            aria-label="模拟推演经过天数"
            className="w-full cursor-pointer accent-optic"
          />
        </label>
      </div>

      <div className="grid grid-cols-3 gap-x-3 gap-y-2 rounded-subtle bg-rail p-2 text-xs min-[1320px]:grid-cols-6 [&_.font-mono-num]:mt-1 [&_.font-mono-num]:text-[13px] [&_.font-mono-num]:break-words">
        <div>
          <div className="text-ink2">盈亏平衡点</div>
          <div className="font-mono-num font-bold text-purpleWarn">
            {simResult?.breakevens?.length ? simResult.breakevens.map((b) => fmtUsd(b, 1)).join(" / ") : "--"}
          </div>
        </div>
        <div>
          <div className="text-ink2">{mixed ? "首到期区间最高" : "最大盈利"}</div>
          <div className="font-mono-num font-bold text-up">
            {mixed && simResult ? (
              fmtSignedUsd(simResult.grid_max_profit, 0)
            ) : simResult?.max_profit != null ? (
              fmtSignedUsd(simResult.max_profit, 0)
            ) : simResult?.max_profit === null ? (
              <span title={`当前图示价格范围内最高 ${fmtSignedUsd(simResult.grid_max_profit, 0)}`}>
                无上限
              </span>
            ) : (
              "--"
            )}
          </div>
        </div>
        <div>
          <div className="text-ink2">{mixed ? "首到期区间最低" : "最大亏损"}</div>
          <div className="font-mono-num font-bold text-down">
            {mixed && simResult ? (
              fmtSignedUsd(simResult.grid_max_loss, 0)
            ) : simResult?.max_loss != null ? (
              fmtSignedUsd(simResult.max_loss, 0)
            ) : simResult?.max_loss === null ? (
              <span title={`当前图示价格范围内最低 ${fmtSignedUsd(simResult.grid_max_loss, 0)}`}>无上限</span>
            ) : (
              "--"
            )}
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
          <div className="font-mono-num font-semibold text-gold">{fmtSignedUsd(netGreeks?.net_theta, 1)}</div>
        </div>
        <div>
          <div className="text-ink2">
            净 <OptionTermTooltip term="Vega" />
          </div>
          <div className="font-mono-num font-semibold text-optic">{fmtSignedUsd(netGreeks?.net_vega, 1)}</div>
        </div>
      </div>
    </div>
  );
}

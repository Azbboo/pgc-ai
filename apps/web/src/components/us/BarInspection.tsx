"use client";

import { fmtUsd, type NormalizedChartBar } from "@/lib/usOptionsHelpers";

/** Intraday chart times are already normalized to the New York wall clock. */
export function chartStamp(bar: NormalizedChartBar) {
  if (typeof bar.time === "string") return bar.time;
  const stamp = new Date(Number(bar.time) * 1000);
  return Number.isFinite(stamp.valueOf()) ? stamp.toISOString().slice(0, 16).replace("T", " ") : "时间待核";
}

export function BarInspection({ bar, right }: { bar: NormalizedChartBar; right: boolean }) {
  return (
    <aside
      role="status"
      aria-label="美股图表读数"
      className={
        "pointer-events-none absolute top-1.5 z-10 w-40 max-w-[65%] rounded-subtle bg-panel/95 px-3 py-2 text-[11px] leading-4 text-ink2 shadow-lg backdrop-blur-sm " +
        (right ? "right-10" : "left-2")
      }
    >
      <time className="font-mono-num text-ink1">美东 {chartStamp(bar)}</time>
      <dl className="mt-1 grid grid-cols-[auto_minmax(0,1fr)] gap-x-2">
        {(
          [
            ["开", bar.open],
            ["高", bar.high],
            ["低", bar.low],
            ["收", bar.close],
            ["成交量", bar.volume],
          ] as const
        ).map(([label, value]) => (
          <div className="contents" key={label}>
            <dt>{label}</dt>
            <dd
              className={
                "font-mono-num text-right " +
                (label === "收" && value !== bar.open
                  ? value > bar.open
                    ? "text-up"
                    : "text-down"
                  : "text-ink1")
              }
            >
              {label === "成交量" ? value.toLocaleString("en-US") : fmtUsd(value)}
            </dd>
          </div>
        ))}
      </dl>
    </aside>
  );
}

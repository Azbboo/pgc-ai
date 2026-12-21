"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { CalendarDays, RotateCcw } from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { dayIsValid } from "./discoveryRoute";

export function DiscoveryDay({
  day,
  asOf,
  change,
}: {
  day: string;
  asOf?: string;
  change: (next: string) => void;
}) {
  const history = useTerminalStore((s) => s.rollingDays);
  const dates = [
    ...new Set([day, asOf, ...history.map((d) => d.iso)].filter((d): d is string => !!d && dayIsValid(d))),
  ]
    .sort()
    .reverse();
  return (
    <div className="flex shrink-0 items-center gap-0.5">
      <label
        className={
          "relative inline-flex h-7 cursor-pointer items-center gap-1 rounded-subtle px-1.5 text-[11px] hover:bg-subtle " +
          (day ? "bg-gold/10 text-gold" : "text-ink2")
        }
      >
        <CalendarDays size={14} />
        {day && <span className="hidden lg:inline">回看</span>}
        <PrecisionSelect
          value={day}
          onChange={change}
          aria-label="选择交易日"
          className="font-mono-num tabular-nums max-sm:!px-1 max-sm:!text-[11px]"
          placeholder={asOf || "最新"}
          options={[["", "跟随最新交易日"], ...dates.map((date) => [date, date] as const)]}
        />
      </label>
      {day && (
        <button
          className="hidden h-8 w-7 place-items-center sm:grid text-ink2 hover:text-optic"
          title="回到最新交易日"
          aria-label="回到最新交易日"
          onClick={() => change("")}
        >
          <RotateCcw size={14} />
        </button>
      )}
    </div>
  );
}

export function InvalidDay({ reset }: { reset: () => void }) {
  return (
    <section className="pgc-surface flex min-h-44 flex-col items-center justify-center gap-4 text-sm">
      <p role="alert">交易日格式不正确，请重新选择。</p>
      <button className="desk-button bg-subtle" onClick={reset}>
        回到最新交易日
      </button>
    </section>
  );
}

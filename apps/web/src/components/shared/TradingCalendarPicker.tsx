"use client";

import { History } from "lucide-react";
import { useMemo } from "react";
import { fmtPct } from "@/lib/formatters";
import { pulseValue } from "@/lib/marketPulse";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { RollingDayPulse } from "@/types/terminal";
import { SessionPicker } from "./SessionPicker";
import { sessionList, weekday } from "./sessionDates";

function DayPreview({ day }: { day: RollingDayPulse }) {
  const change = pulseValue(day, "shPct");
  const limits = pulseValue(day, "zt");
  return (
    <div className="mt-2 grid gap-1 rounded-subtle bg-subtle p-3 text-[11px]">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono-num font-semibold">{day.iso}</span>
        <span className="text-ink2">{weekday(day.iso)}</span>
        <span className="text-gold">{day.regime}</span>
      </div>
      <div className="font-mono-num flex flex-wrap gap-2 text-[10px] text-ink2">
        <span>
          上证{" "}
          <b className={change == null || change === 0 ? "text-ink1" : change > 0 ? "text-up" : "text-down"}>
            {pulseValue(day, "shClose")?.toFixed(0) ?? "—"} ({change == null ? "—" : fmtPct(change)})
          </b>
        </span>
        <span>额 {pulseValue(day, "amtYi") != null ? day.amt : "—"}</span>
        {limits != null && (
          <span>
            涨停 <b className="text-up">{limits}</b> 家
          </span>
        )}
      </div>
    </div>
  );
}

export function TradingCalendarPicker({
  align = "left",
  onSelectDate,
}: {
  align?: "left" | "right";
  onSelectDate?: (iso: string) => void;
}) {
  const rollingDays = useTerminalStore((s) => s.rollingDays);
  const dayIdx = useTerminalStore((s) => s.dayIdx);
  const setDayIdx = useTerminalStore((s) => s.setDayIdx);
  const records = useMemo(
    () => new Map(rollingDays.map((day, idx) => [day.iso, { idx, day }])),
    [rollingDays]
  );
  const days = useMemo(() => sessionList(records.keys()), [records]);
  const active = rollingDays[dayIdx] ?? rollingDays.at(-1);
  if (!active || !days.length) return null;
  const index = days.indexOf(active.iso);
  const last = days.length - 1;
  const change = pulseValue(active, "shPct");
  const shortcuts = [{ label: "最新交易日", date: days[last] }];
  if (last >= 1) shortcuts.push({ label: "前一日", date: days[last - 1] });
  if (last >= 5) shortcuts.push({ label: "5日前", date: days[last - 5] });
  const friday = days
    .slice(0, last)
    .reverse()
    .find((d) => weekday(d) === "周五");
  if (friday && !shortcuts.some((s) => s.date === friday))
    shortcuts.push({ label: "最近周五", date: friday });
  if (last >= 20) shortcuts.push({ label: "20日前", date: days[last - 20] });
  return (
    <SessionPicker
      label="选择交易日"
      triggerTitle="打开交易日历"
      align={align}
      value={active.iso}
      days={days}
      latest={days[last]}
      previous={days[index - 1]}
      next={days[index + 1]}
      hint={days.length + " 个交易日"}
      select={(iso) => {
        const hit = records.get(iso);
        if (hit) {
          setDayIdx(hit.idx);
          onSelectDate?.(iso);
        }
      }}
      shortcuts={shortcuts.map((s) => ({ ...s, active: s.date === active.iso }))}
      badge={
        <>
          <span
            className={
              "font-mono-num hidden rounded-subtle px-1.5 py-0.5 text-[10px] font-semibold sm:inline " +
              (change == null || change === 0
                ? "text-ink2"
                : change > 0
                  ? "bg-up/15 text-up"
                  : "bg-down/15 text-down")
            }
          >
            {change == null ? "—" : fmtPct(change)}
          </span>
          {index < last && (
            <span className="hidden items-center gap-0.5 rounded-subtle bg-gold/15 px-1.5 py-0.5 text-[10px] font-semibold text-gold md:inline-flex">
              <History size={10} />
              历史
            </span>
          )}
        </>
      }
      cell={(day) => {
        const pct = pulseValue(records.get(day)?.day, "shPct");
        return {
          label: weekday(day) + (pct == null ? "" : " 上证" + fmtPct(pct)),
          value: pct == null ? "—" : fmtPct(pct, 1),
          tone: !pct ? "text-ink2" : pct > 0 ? "text-up" : "text-down",
        };
      }}
      preview={(iso) => <DayPreview day={records.get(iso)!.day} />}
    />
  );
}

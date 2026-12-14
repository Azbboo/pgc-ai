"use client";

import { useMemo } from "react";
import { History } from "lucide-react";
import type { AuctionDateItem } from "@/types/callAuction";
import { SessionPicker } from "@/components/shared/SessionPicker";
import { auctionSessions, weekday } from "@/components/shared/sessionDates";
import { shanghaiDay } from "./auctionPlan";

export { weekday as getAuctionWeekdayCn };
export function emotionBadgeTone(label: string): { pill: string; cellText: string } {
  if (label === "高潮" || label === "发酵")
    return { pill: "bg-up/15 text-up border-up/35", cellText: "text-up" };
  if (label === "启动") return { pill: "bg-gold/15 text-gold border-gold/35", cellText: "text-gold" };
  if (label === "分歧") return { pill: "bg-optic/15 text-optic border-optic/35", cellText: "text-optic" };
  if (label === "退潮" || label === "冰点")
    return { pill: "bg-down/15 text-down border-down/35", cellText: "text-down" };
  return { pill: "bg-subtle text-ink2 border-hairline", cellText: "text-ink2" };
}

export interface AuctionDatePickerProps {
  availableDates: AuctionDateItem[];
  selectedDate: string;
  fallbackDate?: string;
  onSelectDate: (nextDate: string) => void;
  align?: "left" | "right";
}

function Preview({ day, item }: { day: string; item?: AuctionDateItem }) {
  return (
    <div className="mt-2 grid min-h-[66px] gap-1 rounded-[var(--subtle-radius)] bg-subtle p-2.5 text-[11px]">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="font-mono-num tabular-nums font-semibold text-ink1">{day}</span>
        <span className="text-ink2">{weekday(day)}</span>
        {item?.emotion_label && (
          <span className={emotionBadgeTone(item.emotion_label).cellText}>{item.emotion_label}</span>
        )}
        {item && (
          <span className="font-mono-num tabular-nums text-ink2">{item.is_frozen ? "09:25 已定格" : "未定格"}</span>
        )}
      </div>
      {item ? (
        <div className="flex flex-wrap items-center gap-x-3 text-ink2">
          <span className="min-w-0 truncate">
            领涨主线 <b className="text-ink1">{item.top_sector_name || "暂无主线记录"}</b>
          </span>
          <span className="font-mono-num tabular-nums">
            竞价 <b className="text-ink1">{item.stock_count}</b> 只
          </span>
        </div>
      ) : (
        <p className="text-ink2">当日无竞价归档，仍可核对盘前计划。</p>
      )}
    </div>
  );
}

export function AuctionDatePicker({
  availableDates,
  selectedDate,
  fallbackDate,
  onSelectDate,
  align = "left",
}: AuctionDatePickerProps) {
  const today = shanghaiDay();
  const records = useMemo(
    () => new Map(availableDates.filter((d) => d.trade_date <= today).map((item) => [item.trade_date, item])),
    [availableDates, today]
  );
  const days = useMemo(() => auctionSessions(Array.from(records.keys()), today), [records, today]);
  const archives = days.filter((d) => records.has(d)).reverse();
  const active = selectedDate || fallbackDate || archives[0] || today;
  const item = records.get(active);
  const shortcuts = [{ label: "跟随市场", date: "" }];
  if (archives.length > 0) shortcuts.push({ label: "最近有记录", date: archives[0] });
  for (const idx of [5, 20]) {
    if (archives.length > idx) shortcuts.push({ label: "前 " + idx + " 次记录", date: archives[idx] });
  }
  const newer = days.find((d) => d > active);
  const older = days.filter((d) => d < active).at(-1);
  return (
    <SessionPicker
      variant="auction"
      label="选择竞价日"
      triggerTitle="打开竞价日历"
      triggerLabel={"切换竞价日 " + active}
      align={align}
      value={active}
      days={days}
      latest={archives[0]}
      previous={older}
      next={newer}
      badge={
        <>
          {item?.emotion_label && (
            <span
              className={
                "hidden rounded px-1.5 py-1 text-[10px] font-semibold leading-none sm:inline " +
                emotionBadgeTone(item.emotion_label).pill
              }
            >
              {item.emotion_label}
            </span>
          )}
          {selectedDate && (
            <span className="inline-flex items-center gap-0.5 rounded bg-purpleWarn/15 px-1.5 py-1 text-[10px] font-semibold leading-none text-purpleWarn">
              <History size={10} />
              回放
            </span>
          )}
        </>
      }
      hint={archives.length + " 次竞价记录"}
      shortcuts={shortcuts.map((s) => ({ ...s, active: s.date === selectedDate }))}
      select={onSelectDate}
      cell={(day) => {
        const entry = records.get(day);
        if (!entry) return { label: "核对盘前计划", title: "无竞价归档，仍可核对盘前计划", empty: true };
        const value = entry.emotion_label || (entry.is_frozen ? "定格" : "待核");
        return {
          label: weekday(day) + " " + value + " 竞价 " + entry.stock_count + " 只",
          value,
          tone: emotionBadgeTone(value).cellText,
        };
      }}
      preview={(iso) => <Preview day={iso} item={records.get(iso)} />}
    />
  );
}

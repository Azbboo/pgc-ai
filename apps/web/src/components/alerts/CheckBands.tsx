"use client";

import { checkWindows, type CheckInterval } from "./checkWindows";
import { localTime } from "./memberAlerts";

const time = (n: number) => localTime(new Date(n * 1000).toISOString());
export function CheckBands({ intervals, checks }: { intervals?: CheckInterval[]; checks?: string }) {
  const parts = checkWindows(intervals, checks);
  if (!parts.length) return null;
  return (
    <details className="rounded-xl bg-panel px-2.5">
      <summary className="flex min-h-9 cursor-pointer list-none items-center gap-2 text-[11px] text-optic">
        <span aria-hidden className="flex h-1.5 min-w-0 flex-1 overflow-hidden rounded-full bg-subtle">
          {parts.map((r, i) => (
            <i
              key={i}
              style={{ flex: r.slots, marginLeft: i && r.from !== parts[i - 1].until ? 3 : 0 }}
              className={r.seen ? "bg-optic" : "bg-gold"}
            />
          ))}
        </span>
        分段明细
      </summary>
      <ol className="max-h-36 space-y-1 overflow-y-auto pb-2 text-[11px]">
        {parts.map((r, i) => {
          const from = time(r.from),
            until = time(r.until);
          return (
            <li key={i} className="flex flex-wrap justify-between gap-x-2">
              <span className="font-mono-num text-ink2">
                {from} — {from.slice(0, 5) === until.slice(0, 5) ? until.slice(6) : until}
              </span>
              <span className={r.seen ? "text-optic" : "text-gold"}>
                {r.seen ? "已核" : "缺检查"} · {r.slots} 段
              </span>
            </li>
          );
        })}
      </ol>
    </details>
  );
}

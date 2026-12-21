"use client";

import { useMemo } from "react";
import type { MainlinesComparePayload, SectorHistoryPayload } from "@/lib/sectorResonanceApi";
import { tone } from "./themeDiscovery";
import { minuteCursor, minuteRows } from "./minuteModel";
import { CompareChart } from "./CompareChart";
import { MinuteMatrix, MinuteShifts, MinuteStrip, minuteLabel } from "./MinuteRotation";
import { setFilters } from "./discoveryRoute";

function move(time: string) {
  setFilters({ at: time });
}

export function SectorMinutes({
  data,
  history,
  selected,
  stamp,
  expanded,
  panel = "走势",
  jump,
  open,
}: {
  data?: MainlinesComparePayload;
  history?: SectorHistoryPayload;
  selected: string;
  stamp: string;
  expanded?: boolean;
  panel?: string;
  jump?: (code: string) => void;
  open?: (time: string, code: string) => void;
}) {
  const rows = useMemo(
    () =>
      data
        ? minuteRows(data.mainlines)
        : history
          ? [
              {
                code: history.sector_code,
                name: history.sector_name,
                color: "#38BDF8",
                points: new Map((history.intraday_curve ?? []).map((p) => [p.time, p])),
              },
            ]
          : [],
    [data, history]
  );
  const archived = (data ?? history)?.intraday_archived;
  const actual = useMemo(
    () => Array.from(new Set(rows.flatMap((row) => [...row.points.keys()]))).sort(),
    [rows]
  );
  const stamps = useMemo(
    () => (stamp && actual.length && !actual.includes(stamp) ? [...actual, stamp].sort() : actual),
    [actual, stamp]
  );
  const cursor = minuteCursor(stamps, stamp);
  const item = rows.find((r) => r.code === selected)?.points.get(cursor);
  const controls = { rows, stamps, cursor, onMove: move };
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center gap-x-2 text-[11px] text-ink2">
        <span className="font-mono-num">{(data ?? history)?.trade_date}</span>
        <span>{archived ? "收盘归档" : "按当日资料复算"} · 成分股等权</span>
        <div className="ml-auto min-w-40 max-w-[32rem] flex-1">
          <MinuteStrip {...controls} />
        </div>
      </div>
      {data && (
        <div className="flex items-center gap-1.5 overflow-x-auto">
          {rows.map((row) => {
            const p = row.points.get(cursor);
            return (
              <button
                type="button"
                key={row.code}
                onClick={() => jump?.(row.code)}
                aria-pressed={row.code === selected}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-subtle bg-subtle/60 px-2.5 py-2 text-xs hover:bg-subtle aria-pressed:bg-optic/10 aria-pressed:font-semibold"
              >
                <span className="inline-block h-2 w-2 rounded-full" style={{ backgroundColor: row.color }} />
                {row.name}
                <span className={"font-mono-num " + (p?.pct_chg == null ? "text-ink2" : tone(p.pct_chg))}>
                  {minuteLabel(p)}
                </span>
              </button>
            );
          })}
        </div>
      )}
      {!data && cursor && (
        <div className="font-mono-num flex flex-wrap gap-x-3 text-xs text-ink2" aria-live="polite">
          <span>
            涨跌{" "}
            <b className={item?.pct_chg == null ? "" : tone(item.pct_chg)}>
              {item?.pct_chg == null ? "待补" : minuteLabel(item)}
            </b>
          </span>
          {item && (
            <span>
              覆盖 {item.observed}/{item.total} 只
            </span>
          )}
          {item?.breadth != null && <span>红盘 {item.breadth.toFixed(1)}%</span>}
        </div>
      )}
      {open && panel === "强弱矩阵" && stamps.length ? (
        <MinuteMatrix {...controls} open={open} />
      ) : open && panel === "轮动线索" && stamps.length ? (
        <MinuteShifts {...controls} open={open} />
      ) : (
        <CompareChart {...controls} selected={selected} expanded={expanded} />
      )}
      {!!stamps.length && (
        <p className="text-[11px] leading-5 text-ink2">成分股行情不齐时只显示覆盖数。分时净流入待补。</p>
      )}
      {!stamps.length && (
        <button
          type="button"
          onClick={() => setFilters({ horizon: 20 })}
          className="rounded-subtle bg-optic/10 px-3 py-2 text-xs text-optic"
        >
          查看近 20 日走势与资金
        </button>
      )}
    </div>
  );
}

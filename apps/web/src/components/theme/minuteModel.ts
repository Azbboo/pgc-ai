import type { MainlineCompareItem, SectorIntradayPoint } from "@/lib/sectorResonanceApi";

export function minuteValue(t: string) {
  const [h, m] = t.split(":").map(Number);
  return h * 60 + m;
}

/** Every blank minute remains a null, including a gap between the two sessions. */
export function minuteAxis(stamps: string[]) {
  if (!stamps.length) return [];
  const times = stamps.map(minuteValue);
  const start = Math.min(...times),
    end = Math.max(...times);
  const axis: string[] = [];
  for (let t = start; t <= end; t++) {
    if (t > 690 && t < 780) {
      if (t === 691) axis.push("");
      continue;
    }
    axis.push(String(Math.floor(t / 60)).padStart(2, "0") + ":" + String(t % 60).padStart(2, "0"));
  }
  return axis;
}

export type MinuteRow = {
  code: string;
  name: string;
  color: string;
  points: Map<string, SectorIntradayPoint>;
};

export function minuteRows(lines: MainlineCompareItem[]) {
  return lines.map((m) => ({
    code: m.sector_code,
    name: m.sector_name,
    color: m.color,
    points: new Map((m.intraday_curve ?? []).map((p) => [p.time, p])),
  }));
}

export type LineRow = Omit<MinuteRow, "points"> & { points: Map<string, { pct_chg: number | null }> };
export function minuteValues(axis: string[], points: LineRow["points"]) {
  return axis.map((t) => points.get(t)?.pct_chg ?? null);
}

export function minuteShifts(stamps: string[], rows: MinuteRow[]) {
  return stamps
    .slice(1)
    .flatMap((time, i) => {
      const start = stamps[i];
      if (minuteValue(time) - minuteValue(start) !== 1) return [];
      const ranked = rows
        .flatMap((row) => {
          const before = row.points.get(start)?.pct_chg,
            last = row.points.get(time)?.pct_chg;
          if (before == null || last == null) return [];
          const diff = Number((last - before).toFixed(2));
          return [{ code: row.code, name: row.name, diff }];
        })
        .sort((a, b) => b.diff - a.diff);
      const gained = ranked[0],
        lost = ranked.at(-1);
      return gained?.diff > 0 && lost && lost.diff < 0 ? [{ time, start, gained, lost }] : [];
    })
    .reverse();
}

export function minuteCursor(stamps: string[], target: string) {
  return stamps.includes(target) ? target : (stamps.at(-1) ?? "");
}

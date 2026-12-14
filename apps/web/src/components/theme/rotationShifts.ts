import type { MainlinesComparePayload } from "@/lib/sectorResonanceApi";

export function rotationShifts(data: MainlinesComparePayload) {
  return data.dates
    .slice(1)
    .flatMap((day, i) => {
      const rows = data.mainlines
        .flatMap((m) => {
          const before = m.observations[i],
            now = m.observations[i + 1];
          if (!before || !now || now.day !== day || data.dates[i] !== before.day) return [];
          const diff = Number((now.share - before.share).toFixed(2));
          return Number.isFinite(diff)
            ? [{ code: m.sector_code, name: m.sector_name, diff, phase: now.phase, breadth: now.breadth }]
            : [];
        })
        .sort((a, b) => b.diff - a.diff);
      const gained = rows[0],
        lost = rows.at(-1);
      return gained?.diff > 0 && lost && lost.diff < 0 ? [{ day, gained, lost }] : [];
    })
    .reverse();
}

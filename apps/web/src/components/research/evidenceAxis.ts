import type { DailyRow } from "@/components/replay/graphics/series";
import type { ResearchEvent } from "@/lib/researchNotesApi";

export type Origin = ResearchEvent["origin"] | "all";
const close = (day: string) => Date.parse(day + "T15:00:00+08:00");

export function alignEvidence(
  rows: DailyRow[],
  events: ResearchEvent[],
  symbol: string,
  until: string,
  origin: Origin,
  pick: number | null
) {
  const cut = Math.min(Date.parse(until), pick == null ? Infinity : close(rows[pick]?.time ?? ""));
  const markers = new Map<number, ResearchEvent[]>();
  const dated = events
    .flatMap((entry) => {
      if (entry.symbol !== symbol || (origin !== "all" && entry.origin !== origin)) return [];
      const at = Date.parse(entry.first_seen);
      if (
        !Number.isFinite(at) ||
        !(at <= cut) ||
        (entry.released_at && !(Date.parse(entry.released_at) <= at))
      )
        return [];
      const index = rows.findIndex((row) => close(row.time) >= at && close(row.time) <= cut);
      if (index >= 0 && rows[index].candle) {
        markers.set(index, [...(markers.get(index) ?? []), entry]);
      }
      return [{ entry, at, index }];
    })
    .sort((a, b) => b.at - a.at);
  let last = -20;
  const annotated = rows.map((row, i) => {
    const items = markers.get(i);
    if (!items?.length) return row;
    const selected = pick === i;
    const label = selected || i - last >= 6 ? (items.length > 1 ? items.length + " 项" : items[0].kind) : "";
    if (label) last = i;
    const personal = items.every((e) => e.origin === "note" || e.origin === "plan");
    return { ...row, eventMark: { label, selected, personal } };
  });
  const lastVisible = rows.reduce((n, r, i) => (close(r.time) <= cut ? i : n), -1);
  return { annotated, dated, lastVisible };
}

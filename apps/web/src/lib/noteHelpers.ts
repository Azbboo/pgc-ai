import type { ResearchHorizon, ResearchNote } from "@/lib/researchNotesApi";

export const periods = { general: "综合", short: "短线", trend: "趋势" } as const;
export type NoteHorizonFilter = ResearchHorizon | "all";

export function noteWatchHref(note: Pick<ResearchNote, "symbol">) {
  return "/?" + new URLSearchParams({ symbol: note.symbol });
}

export function predatesDecision(saved: string, day?: string | null) {
  if (!day) return false;
  const stamp = Date.parse(saved);
  return Number.isFinite(stamp) && stamp > Date.parse(day + "T15:00:00+08:00");
}

export function filterNotes(
  notes: ResearchNote[],
  tasks: boolean,
  horizon: NoteHorizonFilter,
  symbol: string | null,
  focused?: string
) {
  const visible = notes.filter(
    (n) =>
      (!tasks || n.tracking) &&
      (!focused || n.id === focused) &&
      (!symbol || n.symbol === symbol) &&
      (horizon === "all" || (n.horizon ?? "general") === horizon)
  );
  if (tasks) {
    const rank = (n: ResearchNote) =>
      !n.tracking?.active ? 3 : n.tracking.status === "due" ? 0 : n.last_attempt?.issue ? 1 : 2;
    visible.sort((a, b) => rank(a) - rank(b) || (a.deadline ?? "z").localeCompare(b.deadline ?? "z"));
  }
  return visible;
}

export function checkTime(iso: string | null) {
  if (!iso || !Number.isFinite(Date.parse(iso))) return "时间未留存";
  return new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Asia/Shanghai",
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(iso));
}

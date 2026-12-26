import type { RollingDayPulse, WorkstationView } from "@/types/core";

/** A local inspection day may narrow the source window, never expand it. */
export function researchCursor(params: Pick<URLSearchParams, "get">) {
  const until = params.get("day") ?? "";
  const day = params.get("reviewAt") ?? "";
  const valid = (v: string) =>
    /^\d{4}-\d{2}-\d{2}$/.test(v) &&
    Number.isFinite(Date.parse(v)) &&
    new Date(v).toISOString().slice(0, 10) === v;
  return params.get("cutoff") === "1" && valid(until) && valid(day) && day <= until ? day : null;
}

type Input = {
  view: WorkstationView;
  search: string;
  days: Pick<RollingDayPulse, "iso">[];
  calendar: number;
  overview: string | null;
};

// A date chosen in review belongs to the calendar pages. It must not relabel a live chart.
export function marketDate({ view, search, days, calendar, overview }: Input) {
  const latest = Math.max(0, days.length - 1);
  const params = new URLSearchParams(search);
  const panel = params.get("panel");
  const tab = params.get("tab");
  const isThemeCalendar =
    view === "theme" &&
    (panel === "echelon" || panel === "atlas" || tab === "echelon" || tab === "atlas");
  const queryBound =
    (view === "theme" && !isThemeCalendar) ||
    (view === "screener" && params.get("mode") !== "evolution") ||
    (view === "review" && params.has("day"));
  const useCalendar = view === "review" || isThemeCalendar;
  const date = queryBound
    ? params.get("day")
    : view === "watch"
      ? overview
      : useCalendar && calendar < latest
        ? days[calendar]?.iso
        : null;
  const missingDate = queryBound && view === "review" && !date;
  // An explicit URL cutoff stays frozen even when the selected day is the latest.
  const day = missingDate ? "日期待核" : date || null;
  const index = day ? days.findIndex((row) => row.iso === day) : latest;
  const source = queryBound ? "link" : view === "watch" ? "overview" : "calendar";
  return { day, index, source, latest } as const;
}

import { CN_CASH_SESSIONS } from "@pgc-ai/api-contract";

const closures = new Set<string>(CN_CASH_SESSIONS.closed);
const published = new Set<number>(CN_CASH_SESSIONS.years);
const dayMs = 86_400_000;

export function calendarState(iso: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return "unknown";
  const date = new Date(iso + "T00:00:00Z");
  if (!Number.isFinite(date.getTime()) || date.toISOString().slice(0, 10) !== iso) return "unknown";
  if (!published.has(date.getUTCFullYear())) return "unknown";
  if (date.getUTCDay() === 0 || date.getUTCDay() === 6) return "weekend";
  return closures.has(iso) ? "closed" : "trading";
}

export function nextSession(iso: string, direction: 1 | -1 = 1) {
  if (calendarState(iso) === "unknown") return null;
  const time = Date.parse(iso + "T00:00:00Z");
  for (let n = 1; n <= 20; n++) {
    const next = new Date(time + n * dayMs * direction).toISOString().slice(0, 10);
    const state = calendarState(next);
    if (state === "unknown") return null;
    if (state === "trading") return next;
  }
  return null;
}

export function cnSession(now: Date) {
  const at = new Date(now.getTime() + 8 * 3600_000);
  if (!Number.isFinite(at.getTime()))
    return { day: "", minute: -1, phase: "日历待核", state: "unknown" } as const;
  const day = at.toISOString().slice(0, 10);
  const minute = at.getUTCHours() * 60 + at.getUTCMinutes();
  const state = calendarState(day);
  // 14:30 is a desk workflow cue. The closing call itself starts at 14:57.
  const phase =
    state === "unknown"
      ? "日历待核"
      : state === "weekend"
        ? "周末"
        : state === "closed"
          ? "休市"
          : minute < 555
            ? "盘前"
            : minute < 565
              ? "竞价"
              : minute < 570
                ? "等待开盘"
                : minute < 690
                  ? "早盘"
                  : minute < 780
                    ? "午间"
                    : minute < 870
                      ? "午盘"
                      : minute < 897
                        ? "尾盘"
                        : minute < 900
                          ? "收盘竞价"
                          : "盘后";
  return { day, minute, state, phase } as const;
}

/** The desk rolls forward after the call starts. Weekend preparation still targets the next open. */
export function preparationDate(now: Date) {
  const { minute, day, state } = cnSession(now);
  return state === "trading" && minute < 555 ? day : nextSession(day);
}

/** Last close expected, with five minutes for settlement. No inference outside coverage. */
export function expectedClose(now: Date) {
  const { minute, day, state } = cnSession(now);
  return state === "trading" && minute >= 905 ? day : nextSession(day, -1);
}

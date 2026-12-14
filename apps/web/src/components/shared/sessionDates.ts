import { CN_CASH_SESSIONS } from "@pgc-ai/api-contract";
import { calendarState } from "@/lib/domesticSession";

const day = 86_400_000;
const dateTime = (iso: string) => Date.parse(iso + "T00:00:00Z");
const key = (time: number) => new Date(time).toISOString().slice(0, 10);
export const weekday = (iso: string) =>
  ["周日", "周一", "周二", "周三", "周四", "周五", "周六"][new Date(dateTime(iso)).getUTCDay()] ?? "";

export function sessionList(values: Iterable<string>) {
  return Array.from(new Set(values))
    .filter((iso) => {
      const ms = dateTime(iso);
      return Number.isFinite(ms) && key(ms) === iso;
    })
    .sort();
}

/** A day without an auction archive can still have a user's opening plan.
 * Calendar coverage is finite. Unknown days only appear if an actual archive exists. */
export function auctionSessions(archives: string[], today: string) {
  const dates = archives.filter((iso) => iso <= today);
  for (const year of CN_CASH_SESSIONS.years) {
    for (let ms = Date.UTC(year, 0, 1); ms < Date.UTC(year + 1, 0, 1) && ms <= dateTime(today); ms += day) {
      const iso = key(ms);
      if (calendarState(iso) === "trading") dates.push(iso);
    }
  }
  return sessionList(dates);
}

export function cellsForMonth(iso: string) {
  const date = new Date(dateTime(iso));
  const start = Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), 1);
  const end = Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + 1, 1);
  const column = ((new Date(start).getUTCDay() + 6) % 7) + 1;
  return { column, dates: Array.from({ length: (end - start) / day }, (_, i) => key(start + i * day)) };
}

export function closest(list: string[], iso: string) {
  const target = dateTime(iso);
  return list.reduce(
    (best, v) => (Math.abs(dateTime(v) - target) < Math.abs(dateTime(best) - target) ? v : best),
    list[0]
  );
}

export function monthMove(list: string[], iso: string, direction: number) {
  const months = [...new Set(list.map((k) => k.slice(0, 7)))];
  const next = months[months.indexOf(iso.slice(0, 7)) + direction];
  if (!next) return;
  const days = list.filter((d) => d.startsWith(next));
  const target = Number(iso.slice(-2));
  return days.reduce((best, d) =>
    Math.abs(Number(d.slice(-2)) - target) < Math.abs(Number(best.slice(-2)) - target) ? d : best
  );
}

export function moveSession(list: string[], iso: string, action: string, all = false) {
  const index = list.indexOf(iso);
  if (index < 0) return;
  if (action === "ArrowLeft" || action === "ArrowRight")
    return list[index + (action === "ArrowRight" ? 1 : -1)];
  if (action === "PageUp" || action === "PageDown") return monthMove(list, iso, action === "PageUp" ? -1 : 1);
  const ms = dateTime(iso);
  const start = ms - ((new Date(ms).getUTCDay() + 6) % 7) * day;
  if (action === "Home" || action === "End") {
    const rows = all ? list : list.filter((d) => d >= key(start) && d < key(start + 7 * day));
    return action === "Home" ? rows[0] : rows.at(-1);
  }
  if (action === "ArrowDown" || action === "ArrowUp") {
    const dir = action === "ArrowDown" ? 1 : -1;
    const rows = list.filter((d) => (dir === 1 ? d >= key(start + 7 * day) : d < key(start)));
    return closest(rows, key(ms + dir * 7 * day));
  }
}

export function calendarPosition(
  anchor: { left: number; right: number; top: number; bottom: number },
  width: number,
  height: number,
  viewport: { width: number; height: number; left: number; top: number },
  right: boolean
) {
  const minX = viewport.left + 8,
    minY = viewport.top + 8;
  const edge = minY + viewport.height - 16;
  const maxX = Math.max(minX, minX + viewport.width - width - 16);
  const left = Math.max(minX, Math.min(maxX, right ? anchor.right - width : anchor.left));
  const below = anchor.bottom + 8,
    above = anchor.top - 8 - height;
  const top = below + height <= edge ? below : above >= minY ? above : edge - height;
  return { left, top: Math.max(minY, Math.min(edge - height, top)) };
}

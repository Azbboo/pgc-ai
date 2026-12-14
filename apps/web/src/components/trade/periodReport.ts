import { type Journal, type Fill, reviewed, tradeTime } from "./journal";
import { cashAmount } from "./statement";
import { planTiming } from "./growthProfile";
import { cycleHistory } from "./reviewMetrics";

export const periods = { week: "周", month: "月", quarter: "季", year: "年" } as const;
export type Period = keyof typeof periods;
const dayKey = (d: Date) => d.toISOString().slice(0, 10);

export function windowFor(day: string, period: Period) {
  const anchor = new Date(day + "T00:00:00Z");
  if (!Number.isFinite(anchor.valueOf()) || dayKey(anchor) !== day) throw Error("日期无效");
  if (period === "week") {
    anchor.setUTCDate(anchor.getUTCDate() - ((anchor.getUTCDay() + 6) % 7));
    const start = dayKey(anchor);
    anchor.setUTCDate(anchor.getUTCDate() + 6);
    return { start, end: dayKey(anchor) };
  }
  anchor.setUTCDate(1);
  const months = period === "month" ? 1 : period === "quarter" ? 3 : 12;
  anchor.setUTCMonth(Math.floor(anchor.getUTCMonth() / months) * months);
  const start = dayKey(anchor);
  anchor.setUTCMonth(anchor.getUTCMonth() + months, 0);
  return { start, end: dayKey(anchor) };
}

export function reportDays(journal: Journal, period: Period, today = tradeTime().slice(0, 10)) {
  const days = [
    today,
    ...Object.keys(journal.daily),
    ...[...journal.fills, ...(journal.adjustments ?? [])].map((f) => f.at.slice(0, 10)),
  ];
  return Array.from(new Set(days.map((d) => windowFor(d, period).start)))
    .sort()
    .reverse();
}

function counts<K extends string>(values: (K | undefined | "")[]) {
  const result: Partial<Record<K, number>> = {};
  for (const v of values) if (v) result[v] = (result[v] ?? 0) + 1;
  return result;
}

type Outcome = {
  label: string;
  total: number;
  planned: number;
  adapted: number;
  unplanned: number;
  reasoned: number;
  realized: number | null;
};

export function periodReport(
  journal: Journal,
  period: Period,
  day: string,
  today = tradeTime().slice(0, 10)
) {
  const { start, end } = windowFor(day, period);
  const through = end < today ? end : today;
  const inside = (d: string) => d >= start && d.slice(0, 10) <= through;
  const rows = journal.fills.filter((f) => inside(f.at));
  const daily = Object.values(journal.daily)
    .filter((d) => inside(d.day))
    .sort((a, b) => b.day.localeCompare(a.day));
  const sells = rows.filter((f) => f.side === "sell" && f.realized != null && Number.isFinite(f.realized));
  const executed = new Set(rows.map((f) => f.at.slice(0, 10)));
  const covered = daily.filter((d) => d.complete && executed.has(d.day)).length;
  const posted = (journal.adjustments ?? []).filter((p) => p.at.slice(0, 10) <= through);
  const cycles = cycleHistory(
    journal.fills.filter((f) => f.at.slice(0, 10) <= through),
    posted
  );
  const touched = cycles.filter((c) => c.rows.some((f) => inside(f.at)));
  const complete = touched.filter((c) => c.quantity === 0);
  const unpricedFees = touched.flatMap((c) => c.rows).filter((f) => f.fee == null);
  const grouped = new Map<string, Outcome>();
  function group(f: Fill) {
    const timing = planTiming(f);
    if (timing === "later") return "成交后保存";
    if (timing === "same" || timing === "unverified") return "先后待核";
    if (timing === "missing") return f.plan || f.plan_snapshot ? "计划未留档" : "无关联计划";
    const horizon = f.plan_snapshot?.book?.terms.horizon;
    if (horizon) return { short: "短线", trend: "趋势", general: "综合" }[horizon];
    return f.plan_snapshot?.source || (f.plan ? "计划未留档" : "无关联计划");
  }
  for (const f of rows) {
    const label = group(f);
    const item = grouped.get(label) ?? {
      label,
      total: 0,
      planned: 0,
      adapted: 0,
      unplanned: 0,
      reasoned: 0,
      realized: null,
    };
    item.total++;
    if (f.discipline) item[f.discipline]++;
    if (f.thesis) item.reasoned++;
    if (f.realized != null && Number.isFinite(f.realized)) item.realized = (item.realized ?? 0) + f.realized;
    grouped.set(label, item);
  }
  const realized = sells.length ? sells.reduce((sum, f) => sum + (f.realized ?? 0), 0) : null;
  return {
    cash: cashAmount(posted.filter((p) => inside(p.at))),
    start,
    end,
    through,
    rows,
    daily,
    sells,
    covered,
    days: executed.size,
    realized,
    fees: rows.reduce((sum, f) => sum + (f.fee ?? 0), 0),
    unknownFee: unpricedFees.length,
    completed: complete.length,
    planned: rows.filter((r) => planTiming(r) === "prior").length,
    later: rows.filter((r) => planTiming(r) === "later").length,
    uncertain: rows.filter(
      (r) => !!(r.plan || r.plan_snapshot) && !["prior", "later"].includes(planTiming(r))
    ).length,
    changes: rows.filter((r) => r.discipline === "adapted"),
    checked: rows.filter(reviewed).length,
    discipline: counts(rows.map((r) => r.discipline)),
    thesis: counts(rows.map((r) => r.thesis)),
    mistakes: counts(rows.map((r) => r.mistake)),
    cases: rows.filter((r) => r.mistake || r.success),
    contexts: [...grouped.values()].sort((a, b) => b.total - a.total),
  };
}

export function executionContrast(f: Fill, close: number, fee: string) {
  if (![close, f.quantity, f.price].every((n) => Number.isFinite(n) && n > 0)) return null;
  const gross = (f.side === "buy" ? f.price - close : close - f.price) * f.quantity;
  const assumption = /^\d{1,7}(\.\d{1,2})?$/.test(fee.trim()) ? Number(fee) : null;
  const net =
    assumption == null || f.fee == null || !Number.isFinite(f.fee) ? null : gross + f.fee - assumption;
  if (!Number.isFinite(gross) || (net != null && !Number.isFinite(net))) return null;
  return { gross, net };
}

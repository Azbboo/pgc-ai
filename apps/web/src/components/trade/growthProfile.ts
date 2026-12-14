import { disciplineLabels, mistakeLabels, thesisLabels, tradeTime, type Fill, type Journal } from "./journal";
import { cycleHistory, latestThesis } from "./reviewMetrics";

export const axes = { entry: "开仓时段", plan: "事前计划", duration: "持有天数" } as const;
export type ProfileAxis = keyof typeof axes;
export type ProfileSpan = 90 | 365 | 0;
export const samplesForContext = 10;
const day = 86_400_000;

export const executionLabels = {
  followed: "按计划 · 有事前记录",
  adapted: disciplineLabels.adapted,
  unplanned: disciplineLabels.unplanned,
  unverified: "按计划 · 事前依据待核",
  partial: "执行评价未齐",
};
export type Execution = keyof typeof executionLabels;
export type Mistake = keyof typeof mistakeLabels;
export type Judgment = keyof typeof thesisLabels;

export function planTiming(fill: Fill) {
  const snap = fill.plan_snapshot;
  if (!snap?.version || !fill.plan) return "missing";
  if (
    snap.id !== fill.plan ||
    snap.symbol !== fill.symbol ||
    snap.version !== fill.plan_version ||
    (snap.book && snap.book.version !== snap.version)
  )
    return "unverified";
  // snapshot.recorded_at is the time of bookkeeping, not when the plan was made.
  // Adding a stock to research doesn't freeze its later price levels. Checks and links
  // can also be recorded after the original terms were confirmed.
  if (snap.id.startsWith("pool:")) return "unverified";
  if (snap.book && !snap.book.terms_at && !["save", "restore"].includes(snap.book.action))
    return "unverified";
  const raw = snap.book?.terms_at ?? snap.book?.recorded_at ?? snap.saved_at;
  if (!raw || !/(Z|[+-]\d\d:\d\d)$/.test(raw)) return "unverified";
  const saved = Date.parse(raw);
  const at = Date.parse(fill.at + "+08:00");
  if (![saved, at].every(Number.isFinite)) return "unverified";
  if (saved < at) return "prior";
  // An entry timestamped to the minute does not establish ordering within that minute.
  return saved < at + (fill.at.length === 16 ? 60_000 : 1000) ? "same" : "later";
}

function planLabel(fill: Fill) {
  const plan = fill.plan_snapshot;
  if (!plan || planTiming(fill) !== "prior") return "无可核对事前计划";
  const horizon = plan.book?.terms.horizon;
  if (horizon) return { short: "短线", trend: "趋势", general: "综合" }[horizon];
  return fill.plan.startsWith("slot:") ? "核心计划" : "其他事前计划";
}

const byTime = ["开盘至 10 点前", "上午后段", "午后至 14:30 前", "尾盘", "其他时段"];
const lengths = ["当日", "隔日", "2–5 天", "6–20 天", "21 天及以上"];

function entryTime(fill: Fill) {
  const time = fill.at.slice(11, 16);
  if (time >= "09:25" && time < "10:00") return byTime[0];
  if (time >= "10:00" && time <= "11:30") return byTime[1];
  if (time >= "13:00" && time < "14:30") return byTime[2];
  if (time >= "14:30" && time <= "15:00") return byTime[3];
  return byTime[4];
}

function execution(rows: Fill[]): Execution {
  if (rows.some((row) => row.discipline === "unplanned")) return "unplanned";
  if (rows.some((row) => row.discipline === "adapted")) return "adapted";
  if (!rows.every((row) => row.discipline === "planned")) return "partial";
  const identified = rows.filter((row) => row.plan || row.plan_snapshot);
  return planTiming(rows[0]) === "prior" && identified.every((r) => planTiming(r) === "prior")
    ? "followed"
    : "unverified";
}

function describeRound(rows: Fill[]) {
  const first = rows[0],
    last = rows[rows.length - 1];
  const close = last.at.slice(0, 10);
  const days = (Date.parse(close) - Date.parse(first.at.slice(0, 10))) / day;
  const cents = rows
    .filter((f) => f.side === "sell")
    .reduce(
      (n, f) => (f.realized != null && Number.isFinite(f.realized) ? n + Math.round(f.realized * 100) : NaN),
      0
    );
  const net =
    Number.isSafeInteger(cents) && rows.every((f) => f.fee != null && Number.isFinite(f.fee) && f.fee >= 0)
      ? cents / 100
      : null;
  const mistakes = new Set(
    rows.map((f) => f.mistake).filter((m): m is Mistake => !!m && Object.hasOwn(mistakeLabels, m))
  );
  const success = rows.some((f) => f.success);
  const thesis: Judgment | "" = latestThesis(rows)?.thesis || "";
  return {
    rows,
    first,
    last,
    close,
    net,
    days,
    mistakes,
    success,
    execution: execution(rows),
    thesis,
    entry: entryTime(first),
    duration: lengths[days === 0 ? 0 : days === 1 ? 1 : days < 6 ? 2 : days <= 20 ? 3 : 4],
    plan: planLabel(first),
  };
}
export type Round = ReturnType<typeof describeRound>;

export function summarize(rounds: Round[]) {
  const contexts = new Set(rounds.map((r) => r.first.symbol));
  const counts = { followed: 0, adapted: 0, unplanned: 0, unverified: 0, partial: 0 };
  const wins: Round[] = [],
    losses: Round[] = [],
    zero: Round[] = [],
    unknown: Round[] = [];
  const success: Round[] = [],
    marked: Round[] = [];
  for (const r of rounds) {
    counts[r.execution]++;
    if (r.net == null) unknown.push(r);
    else if (r.net === 0) zero.push(r);
    else (r.net > 0 ? wins : losses).push(r);
    if (r.mistakes.size) marked.push(r);
    if (r.success) success.push(r);
  }
  return { rounds, stocks: contexts.size, counts, wins, losses, zero, unknown, success, marked };
}

/** Only the current personal book is eligible. No inferred fills, other books or paper results. */
export function growthProfile(
  journal: Journal,
  axis: ProfileAxis,
  span: ProfileSpan,
  today = tradeTime().slice(0, 10)
) {
  if (journal.account !== "actual") return null;
  const book = journal.book_id || "main";
  const fills = journal.fills.filter((f) => (f.book_id || "main") === book && f.at.slice(0, 10) <= today);
  const since = span ? new Date(Date.parse(today) - (span - 1) * day).toISOString().slice(0, 10) : "";
  const cycles = cycleHistory(
    fills,
    journal.adjustments?.filter((a) => a.book_id === book && a.at.slice(0, 10) <= today)
  );
  const rounds = cycles
    .filter(
      (c) =>
        !c.quantity &&
        !c.rows[0].brought_forward &&
        c.rows[0].side === "buy" &&
        c.rows[c.rows.length - 1].at.slice(0, 10) >= since
    )
    .map((c) => describeRound(c.rows));
  const groups = new Map<string, Round[]>();
  const months = new Map<string, Round[]>();
  for (const r of rounds) {
    const group = r[axis],
      month = r.close.slice(0, 7);
    if (!groups.has(group)) groups.set(group, []);
    if (!months.has(month)) months.set(month, []);
    groups.get(group)!.push(r);
    months.get(month)!.push(r);
  }
  const order = axis === "entry" ? byTime : axis === "duration" ? lengths : null;
  const scenes = [...groups]
    .map(([name, rows]) => ({ name, ...summarize(rows) }))
    .sort((a, b) =>
      order
        ? order.indexOf(a.name) - order.indexOf(b.name)
        : b.rounds.length - a.rounds.length || a.name.localeCompare(b.name, "zh-CN")
    );
  // Describe demonstrated execution only. Do not rank incomplete self-reviews or infer skill from P&L.
  const supported = scenes.flatMap((g) => {
    const judged = g.rounds.filter((r) => r.rows.every((f) => !!f.discipline));
    const adhered = judged.filter((r) => r.execution === "followed");
    if (
      judged.length < samplesForContext ||
      !adhered.length ||
      g.name === "其他时段" ||
      g.name === "无可核对事前计划"
    )
      return [];
    return [{ name: g.name, rounds: adhered, judged: judged.length, total: g.rounds.length }];
  });
  const repeated = (Object.keys(mistakeLabels) as Mistake[])
    .map((key) => ({
      key,
      name: mistakeLabels[key],
      rounds: rounds.filter((r) => r.mistakes.has(key)),
    }))
    .filter((m) => m.rounds.length > 1)
    .sort((a, b) => b.rounds.length - a.rounds.length);
  return {
    ...summarize(rounds),
    since,
    today,
    scenes,
    repeated,
    supported,
    opening: cycles.filter((c) => c.rows[0].brought_forward).length,
    ongoing: cycles.filter((c) => c.quantity > 0).length,
    months: [...months].map(([name, rows]) => ({ name, ...summarize(rows) })),
    recurring: scenes.filter(
      (g) => g.success.length >= 2 && g.name !== "无可核对事前计划" && g.name !== "其他时段"
    ),
  };
}

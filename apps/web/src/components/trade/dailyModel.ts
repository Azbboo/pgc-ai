import { tradeTime, type Daily, type DailyRecord, type Journal } from "./journal";

export type DailyDraft = Omit<Daily, "complete" | "unplanned"> & {
  complete?: boolean;
  unplanned?: boolean;
  source: number;
  activity: string;
};

export function isDiaryDay(value: string | null, today: string): value is string {
  if (!value || !/^\d{4}-\d\d-\d\d$/.test(value) || value > today || value < "0001-01-02") return false;
  const time = new Date(value + "T00:00Z");
  return Number.isFinite(time.getTime()) && time.toISOString().startsWith(value);
}

export function diaryShift(day: string, amount: 1 | -1) {
  const time = new Date(day + "T00:00Z");
  time.setUTCDate(time.getUTCDate() + amount);
  return time.toISOString().slice(0, 10);
}

export function dailyStats(journal: Journal, day: string) {
  const fills = journal.fills.filter((f) => f.at.startsWith(day));
  const postings = journal.adjustments?.filter((p) => p.at.startsWith(day)) ?? [];
  // A diary is about this book on this day, not the revision of every book ever touched.
  const stamp =
    fills.map((f) => [f.seq, f.review_seq ?? 0, f.position_after].join(".")).join(",") +
    "/" +
    postings.map((r) => r.seq).join(",");
  const changes = journal.fills
    .flatMap((f) =>
      (f.review_history ?? []).flatMap((r) => {
        const ms = Date.parse(r.reviewed_at ?? "");
        if (!Number.isFinite(ms) || !r.thesis || !tradeTime(new Date(ms)).startsWith(day)) return [];
        return [{ symbol: f.symbol, name: f.name, at: r.reviewed_at!, thesis: r.thesis, seq: r.review_seq }];
      })
    )
    .sort((a, b) => (b.seq ?? 0) - (a.seq ?? 0));
  return { fills, postings, changes, stamp: stamp + "/" + changes.map((r) => r.seq).join(",") };
}

export function newDraft(day: string, activity: string, saved?: DailyRecord): DailyDraft {
  return {
    day,
    activity,
    source: saved?.review_seq ?? 0,
    complete: saved?.complete,
    unplanned: saved?.unplanned,
    reason: saved?.reason ?? "",
    reflection: saved?.reflection ?? "",
    tomorrow: saved?.tomorrow ?? "",
  };
}

export function dailyChanges(draft: DailyDraft, activity: string, saved?: DailyRecord) {
  return { server: draft.source !== (saved?.review_seq ?? 0), book: draft.activity !== activity };
}

export function dailyEvent(draft: DailyDraft) {
  if (draft.complete == null || draft.unplanned == null) return null;
  return {
    kind: "daily" as const,
    day: draft.day,
    complete: draft.complete,
    unplanned: draft.unplanned,
    reason: draft.unplanned ? draft.reason.trim() : "",
    reflection: draft.reflection.trim(),
    tomorrow: draft.tomorrow.trim(),
  };
}

import { describe, expect, it } from "vitest";
import { dailyChanges, dailyEvent, dailyStats, diaryShift, isDiaryDay, newDraft } from "../dailyModel";
import { type DailyRecord, type Fill, type Journal } from "../journal";

const day = "2026-12-04";
const diary: DailyRecord = {
  day,
  complete: true,
  unplanned: false,
  reason: "",
  reflection: "待核",
  tomorrow: "再看",
  review_seq: 31,
};
const row = {
  seq: 2,
  review_seq: 4,
  at: day + "T10:03",
  symbol: "600410.SH",
  name: "观察",
  review_history: [{ reviewed_at: "2026-12-03T16:00:00Z", thesis: "invalid", review_seq: 4 }],
} as Fill;
const books = (fills: Fill[]) => ({ fills, positions: [], daily: { [day]: diary } }) as unknown as Journal;

describe("三分钟复盘", () => {
  it("能补写无成交的日期，不允许日期溢出和未来日期", () => {
    expect(isDiaryDay(null, day)).toBe(false);
    expect(isDiaryDay("2026-12-05", day)).toBe(false);
    expect(isDiaryDay("2026-11-31", day)).toBe(false);
    expect(isDiaryDay("2026-11-30", day)).toBe(true);
    expect(diaryShift("2024-03-01", -1)).toBe("2024-02-29");
    expect(diaryShift("2025-12-31", 1)).toBe("2026-01-01");
    expect(dailyStats(books([]), day).fills).toEqual([]);
  });
  it("只把明确回答的两项和本人文字传回，历史标识与旧原因不回写", () => {
    expect(dailyEvent(newDraft(day, ""))).toBeNull();
    expect(dailyEvent({ ...newDraft(day, "", diary), reason: "先前答案" })).toEqual({
      kind: "daily",
      day,
      complete: true,
      unplanned: false,
      reason: "",
      reflection: "待核",
      tomorrow: "再看",
    });
  });
  it("核验记录按北京时间归集，账本变化和另一窗口的同日修改要分别核对", () => {
    const stats = dailyStats(books([row]), day);
    expect(stats.changes).toHaveLength(1);
    const draft = newDraft(day, stats.stamp, diary);
    expect(dailyChanges(draft, stats.stamp, { ...diary, review_seq: 32 })).toEqual({
      server: true,
      book: false,
    });
    expect(dailyChanges(draft, dailyStats(books([]), day).stamp, diary)).toEqual({
      server: false,
      book: true,
    });
    expect(
      dailyChanges(
        draft,
        dailyStats(books([row, { ...row, seq: 3, at: "2026-12-03T10:50", review_history: [] }]), day).stamp,
        diary
      )
    ).toEqual({ server: false, book: false });
  });
});

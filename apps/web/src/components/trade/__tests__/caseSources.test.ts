import { describe, expect, it } from "vitest";
import { eligibleCases, resolveCase } from "../caseSources";
import { reviewed, type Fill } from "../journal";

const source: Fill = {
  at: "2026-10-09T11:00",
  symbol: "600410.SH",
  name: "案例",
  side: "buy",
  quantity: 100,
  price: 12,
  fee: 2,
  seq: 2,
  review_seq: 4,
  reason: "",
  plan: "",
  realized: null,
  note: "",
  discipline: "adapted",
  mistake: "timing",
  lesson: "先核对公告",
};
const current: Fill = { ...source, seq: 3, review_seq: undefined, lesson: "", discipline: "", mistake: "" };

describe("private references in a review", () => {
  it("prefers this stock and filters other books, unmarked rows, empty text or later fills", () => {
    const rows = [
      { ...source, seq: 1, symbol: "600411.SH" },
      current,
      { ...source, book_id: "misc" },
      { ...source, lesson: "   " },
      { ...source, mistake: "" as const },
      source,
      { ...source, seq: 5 },
      { ...source, at: "2026-10-10T11:30" },
    ];
    expect(eligibleCases(rows, current).map((f) => f.seq)).toEqual([2, 1]);
  });
  it("distinguishes a stale draft from the frozen version of a saved reference", () => {
    const case_ref = { seq: 2, review_seq: 4 };
    const saved = { ...current, case_ref, case_snapshot: source };
    expect(reviewed(saved)).toBe(true);
    const index = new Map([[2, { ...source, review_seq: 5, lesson: "修订" }]]);
    expect(resolveCase(index, current, case_ref)).toBe(null);
    expect(resolveCase(index, saved, case_ref)).toEqual({ data: source, state: "changed" });
    index.clear();
    expect(resolveCase(index, saved, case_ref)?.state).toBe("void");
  });
});

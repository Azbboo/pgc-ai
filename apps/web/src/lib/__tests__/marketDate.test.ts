import { describe, expect, it } from "vitest";
import { marketDate } from "../marketDate";

const days = ["2026-12-02", "2026-12-03", "2026-12-04"].map((iso) => ({ iso }));
const base = { days, calendar: 1, search: "", view: "watch" as const, overview: null };

describe("行情栏和历史日期", () => {
  it("keeps the cycle calendar on review, the atlas and ladder", () => {
    for (const view of ["review", "echelon", "atlas"] as const) {
      expect(marketDate({ ...base, view })).toMatchObject({ day: days[1].iso, index: 1, source: "calendar" });
    }
    for (const [input, day, index] of [
      ["2026-12-02", days[0].iso, 0],
      ["2026-12-04", days[2].iso, 2],
      ["2025-05-13", "2025-05-13", -1],
      ["", "日期待核", -1],
    ] as const) {
      expect(marketDate({ ...base, view: "review", search: "tab=signals&day=" + input })).toMatchObject({
        day,
        index,
        source: "link",
      });
    }
    for (const view of ["watch", "trade", "agent", "research", "theme", "screener"] as const) {
      expect(marketDate({ ...base, view })).toMatchObject({ day: null, index: 2 });
    }
  });
  it("never shows the latest pulse as a missing historical day", () => {
    expect(marketDate({ ...base, overview: "2026-11-20" })).toMatchObject({
      day: "2026-11-20",
      index: -1,
      source: "overview",
    });
    expect(marketDate({ ...base, view: "research", search: "cutoff=1" })).toMatchObject({ index: -1 });
    expect(marketDate({ ...base, view: "screener", search: "day=bad" })).toMatchObject({ index: -1 });
  });
  it("distinguishes a link to a past decision from the latest stock study", () => {
    const day = days[0].iso;
    expect(marketDate({ ...base, overview: day })).toMatchObject({ day, index: 0, source: "overview" });
    for (const view of ["theme", "research", "screener"] as const) {
      expect(marketDate({ ...base, view, search: "day=" + day + "&cutoff=1" })).toMatchObject({
        day,
        index: 0,
        source: "link",
      });
    }
    expect(marketDate({ ...base, view: "research", search: "day=" + day })).toMatchObject({
      day: null,
      index: 2,
    });
    expect(marketDate({ ...base, view: "screener", search: "day=" + day + "&mode=evolution" })).toMatchObject(
      { day: null, index: 2 }
    );
  });
});

it("历史研究的选中日同步指数，限定在原始截止日以内", () => {
  const view = "research";
  const start = "cutoff=1&day=2026-12-03&reviewAt=";
  expect(marketDate({ ...base, view, search: start + "2026-12-02" })).toMatchObject({
    index: 0,
    day: "2026-12-02",
  });
  for (const invalid of ["2026-12-04", "2026-11-31", "2026-12", ""]) {
    expect(marketDate({ ...base, view, search: start + invalid })).toMatchObject({
      index: 1,
      day: "2026-12-03",
    });
  }
  expect(marketDate({ ...base, view, search: "reviewAt=2026-12-02" }).index).toBe(2);
});

import { describe, expect, it } from "vitest";
import { marketDate } from "../marketDate";

const days = ["2026-12-02", "2026-12-03", "2026-12-04"].map((iso) => ({ iso }));
const base = { days, calendar: 1, search: "", view: "watch" as const, overview: null };

describe("行情栏和历史日期", () => {
  it("keeps the cycle calendar on review and panorama echelon/atlas panels", () => {
    expect(marketDate({ ...base, view: "review" })).toMatchObject({ day: days[1].iso, index: 1, source: "calendar" });
    for (const panel of ["echelon", "atlas"] as const) {
      expect(marketDate({ ...base, view: "theme", search: "panel=" + panel })).toMatchObject({
        day: days[1].iso,
        index: 1,
        source: "calendar",
      });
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
    for (const view of ["watch", "trade", "agent", "theme", "screener"] as const) {
      expect(marketDate({ ...base, view })).toMatchObject({ day: null, index: 2 });
    }
  });

  it("never shows the latest pulse as a missing historical day", () => {
    expect(marketDate({ ...base, overview: "2026-11-20" })).toMatchObject({
      day: "2026-11-20",
      index: -1,
      source: "overview",
    });
    expect(marketDate({ ...base, view: "screener", search: "day=bad" })).toMatchObject({ index: -1 });
  });

  it("distinguishes dated links on theme and screener from evolution mode", () => {
    const day = days[0].iso;
    expect(marketDate({ ...base, overview: day })).toMatchObject({ day, index: 0, source: "overview" });
    for (const view of ["theme", "screener"] as const) {
      expect(marketDate({ ...base, view, search: "day=" + day + "&cutoff=1" })).toMatchObject({
        day,
        index: 0,
        source: "link",
      });
    }
    expect(marketDate({ ...base, view: "screener", search: "day=" + day + "&mode=evolution" })).toMatchObject({
      day: null,
      index: 2,
    });
  });
});

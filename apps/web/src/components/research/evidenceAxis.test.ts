import { describe, expect, it } from "vitest";
import type { ResearchEvent } from "@/lib/researchNotesApi";
import type { DailyRow } from "@/components/replay/graphics/series";
import { alignEvidence } from "./evidenceAxis";

const symbol = "600410.SH";
const rows: DailyRow[] = ["2025-01-03", "2025-01-06", "2025-01-07"].map((time, index) => ({
  time,
  index,
  candle: index === 1 ? null : { open: 1, high: 1, low: 1, close: 1 },
  amount: null,
  ma5: null,
  ma10: null,
}));
const until = "2025-01-07T15:01:00+08:00";
const event: ResearchEvent = {
  id: "a",
  symbol,
  title: "核对",
  source: "披露",
  url: null,
  kind: "公告",
  day: rows[0].time,
  origin: "public",
  released_at: "2025-01-03T06:00:00Z",
  first_seen: "2025-01-03T07:01:00Z",
};

describe("个股事件首次可见", () => {
  it("周五盘后采集，周一缺价保留空位，周二不提前或顺延标记", () => {
    expect(alignEvidence(rows, [event], symbol, until, "all", 0).dated).toEqual([]);
    const view = alignEvidence(rows, [event], symbol, until, "all", 2);
    expect(view.dated[0].index).toBe(1);
    expect(view.annotated.some((r) => r.eventMark)).toBe(false);
  });
  it("过滤其他股票、无效披露和错误时间，盘后记录保留在图表之外", () => {
    const view = alignEvidence(
      rows,
      [
        { ...event, first_seen: until },
        { ...event, first_seen: "2025-01-03T05:00:00Z" },
        { ...event, symbol: "600411.SH" },
        { ...event, first_seen: "2025-01-03T07:00:00Z" },
      ],
      symbol,
      until,
      "all",
      null
    );
    expect(view.dated.map((r) => r.index)).toEqual([-1, 0]);
    expect(view.annotated[0].eventMark?.label).toBe("公告");
    expect(alignEvidence(rows, [event], symbol, until, "note", null).dated).toEqual([]);
  });
});

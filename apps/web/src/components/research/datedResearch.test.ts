import { describe, expect, it } from "vitest";
import { datedRows } from "./DatedResearch";

const symbol = "600519.SH";
const day = "2026-11-23";
const bar = { open: 12, high: 13, low: 11, close: 12, amount_yi: 2, pct_chg: null };
const data = { dates: ["2026-11-20", day], stocks: [{ symbol, name: "样本", bars: [bar, null] }] };

describe("按来源日研究", () => {
  it("拒绝错股票、早一天的快照、混入之后交易日和错位行情", () => {
    expect(datedRows(data, "000001.SZ", day)).toBeUndefined();
    expect(datedRows(data, symbol, "2026-11-24")).toBeUndefined();
    expect(datedRows(data, symbol, "2026-11-20")).toBeUndefined();
    expect(datedRows({ ...data, dates: ["2026-11-24", day] }, symbol, day)).toBeUndefined();
    expect(datedRows({ ...data, dates: [day] }, symbol, day)).toBeUndefined();
  });
  it("所选日期没有报价时保持空位", () => {
    const result = datedRows(data, symbol, day);
    expect(result?.rows.at(-1)).toMatchObject({ time: day, candle: null, ma5: null });
    expect(result?.rows[0].candle?.close).toBe(12);
  });
});

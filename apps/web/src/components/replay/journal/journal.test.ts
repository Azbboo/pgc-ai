import { describe, expect, it } from "vitest";
import { parseReplay, replayHref, type ReplayBar, type ReplayStock } from "../model";
import { bookmark, dayInfo, pct, price, score } from "./journal";

const bar = (close: number, pct_chg: number | null = null, amount_yi: number | null = null): ReplayBar => ({
  close, pct_chg, amount_yi, open: null, high: null, low: null,
});
const symbol = "600000.SH";
const selected: ReplayStock = {
  symbol, name: "甲",
  bars: [bar(10), bar(10.5), bar(11, null, 0), bar(12, 4.5, 3), bar(12.6, 5.05)],
};
const peer: ReplayStock = {
  symbol: "000001.SZ", name: "乙",
  bars: [bar(10), bar(9.9), bar(10), bar(10.5), bar(11.5)],
};
const context = {
  stocks: [peer, selected], selected: symbol, index: 3, period: 1 as const,
  dates: ["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"],
};

describe("replay notebook", () => {
  it("round trips a human-readable private record without losing the pool order or time window", () => {
    const info = dayInfo({ ...context, period: 3 })!;
    const point = bookmark({ symbol, evidence: info.evidence })!;
    expect(point).toEqual({ symbols: [peer.symbol, symbol], selected: symbol, period: 3, day: context.dates[3] });
    const href = replayHref(point.symbols, point.day, point.selected, point.period);
    expect(parseReplay(new URLSearchParams(href.split("?")[1]))).toEqual({
      day: point.day, period: 3, focus: symbol, pool: point.symbols,
    });
    expect(info.quote).toContain("+20.00%");
    expect(info.dayRate).toBeCloseTo(9.0909);
    expect(info.warning).toBe(true);
    expect(info.evidence).toContain("+4.50%");
    expect(info.text).toContain("3.00 亿");
  });

  it("ignores arbitrary notes, duplicate codes, invalid dates and unlisted subjects", () => {
    const { evidence } = dayInfo(context)!;
    expect(bookmark({ symbol, evidence: "普通笔记" })).toBeNull();
    expect(bookmark({ symbol, evidence: evidence.replace("12-03", "02-30") })).toBeNull();
    expect(bookmark({ symbol, evidence: evidence.replace(peer.symbol, symbol) })).toBeNull();
    expect(bookmark({ symbol, evidence: evidence.replace(peer.symbol, "/account") })).toBeNull();
    expect(bookmark({ symbol: "600001.SH", evidence })).toBeNull();
  });

  it("reads no later close when drawing the evidence for a prediction", () => {
    const bars = selected.bars.slice();
    Object.defineProperty(bars, 4, { get() { throw new Error("read a future observation"); } });
    const info = dayInfo({ ...context, stocks: [{ ...selected, bars }, peer] })!;
    expect(info.history.at(-1)?.day).toBe(context.dates[3]);
    expect(info.evidence).not.toContain("2026-12-04");
  });

  it("reports missing or incomparable values and applies the 0.05 percentage point tolerance", () => {
    expect(dayInfo({ ...context, index: 4 })?.warning).toBe(false);
    expect(dayInfo({ ...context, index: 0 })?.rank).toBeNull();
    const info = dayInfo({ ...context, index: 2 });
    expect(info?.gap).toBeNull();
    expect(info?.warning).toBe(false);
    expect(price(NaN)).toBe("—");
    expect(pct(Infinity)).toBe("—");
  });

  it("scores only the same participants and anchors the journal to the forecast date", () => {
    const result = score(context, "下降")!;
    expect(result).toMatchObject({ before: 1, after: 2, verdict: "判断一致" });
    expect(bookmark(result.draft)?.day).toBe(context.dates[3]);
    expect(result.draft.thesis).toContain("12/04 实际下降");
    expect(score(context, "不变")?.verdict).toBe("判断不同");
    const suspended = { symbol: "600111.SH", name: "丙", bars: [null, null, bar(10), null, null] };
    expect(score({ ...context, stocks: [...context.stocks, suspended] }, "下降")).toMatchObject({
      after: 2, verdict: "判断一致",
    });
    const changed = { ...suspended, bars: [null, null, null, bar(10), bar(11)] };
    expect(score({ ...context, stocks: [...context.stocks, changed] }, "下降")).toBeNull();
    expect(score({ ...context, index: 4 }, "下降")).toBeNull();
  });
});

import { describe, expect, it } from "vitest";
import { changeAt, parseReplay, practiceIndex, ranked, replayHref, timelineDays, type ReplayStock } from "./model";

function stock(symbol: string, ...closes: (number | null)[]): ReplayStock {
  const bars = closes.map(close => close === null ? null : {
    close, pct_chg: -8, amount_yi: null, open: null, high: null, low: null,
  });
  return { symbol, name: symbol, bars };
}

describe("固定观察池日线回放", () => {
  it("涨幅用同一交易日历的收盘价，不沿用当日记录或用前值补停牌", () => {
    const row = stock("A", 10, 12, null, 11, 0, Infinity);
    expect(changeAt(row, 3)).toBeNull();
    expect(changeAt(row, 3, 3)).toBeCloseTo(10);
    expect(changeAt(row, 4)).toBeNull();
    expect(changeAt(row, 5, 5)).toBeNull();
    expect(changeAt(row, 0)).toBeNull();
  });

  it("并列名次跳号，缺价不参与排名", () => {
    const rows = [stock("D", null, 2), stock("C", 1, 1), stock("B", 4, 8), stock("A", 3, 6)];
    expect(ranked(rows, 1, 1).map(x => [x.stock.symbol, x.rank])).toEqual([
      ["A", 1], ["B", 1], ["C", 3], ["D", null],
    ]);
  });

  it("进度条不读取当前日之后的广度", () => {
    const row = stock("A", 10, 11, 12);
    Object.defineProperty(row.bars, 2, { get() { throw new Error("提前读取了下一天"); } });
    const days = timelineDays({ dates: ["1", "2", "3"], stocks: [row] }, 1);
    expect(days.map(d => d.counts)).toEqual([null, { up: 1, down: 0, flat: 0, missing: 0 }, null]);
  });

  it("练习需要两天具有相同参评对象且含当前标的", () => {
    const rows = [stock("A", 1, 3, 2), stock("B", 2, 2, 4)];
    expect(practiceIndex(rows, "A", 2, 1)).toBe(1);
    expect(practiceIndex(rows, "C", 1, 1)).toBeNull();
    expect(practiceIndex([...rows, stock("C", 1, 2, null)], "A", 1, 1)).toBeNull();
  });

  it("笔记可还原观察池顺序、日期与周期，拒绝非法日期或重复标的", () => {
    const pool = ["600519.SH", "000001.SZ"];
    const day = "2026-12-04";
    const href = replayHref(pool, day, pool[1], 5);
    expect(parseReplay(new URL(href, "http://localhost").searchParams)).toEqual({ pool, focus: pool[1], day, period: 5 });
    for (const bad of ["pool=AAPL", "pool=600519.SH,600519.SH", "day=2026-02-30", "pool=000001.SZ&focus=600519.SH"]) {
      expect(parseReplay(new URLSearchParams(bad))).toBeNull();
    }
  });
});

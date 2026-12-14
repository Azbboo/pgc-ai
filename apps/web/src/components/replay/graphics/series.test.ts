import { describe, expect, it } from "vitest";
import type { ReplayBar, ReplayStock } from "../model";
import { comparisonRows, continuousMeans, dailyRows, percent, price } from "./series";

const dates = Array.from({ length: 20 }, (_, i) => `2026-03-${String(i + 1).padStart(2, "0")}`);
const bar = (close: number): ReplayBar => ({
  open: close, high: close + 1, low: close - .5, close, amount_yi: 0, pct_chg: null,
});
const stock = (symbol: string, values: (number | null)[]): ReplayStock => ({
  symbol, name: symbol, bars: values.map(value => value === null ? null : bar(value)),
});

describe("回放日线", () => {
  it("保留缺失日的位置，均线按连续有效收盘价分段", () => {
    const a = stock("A", [1, 2, 3, 4, 5, null, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]);
    const rows = dailyRows(a, dates, 15);
    expect(rows[5]).toEqual({ time: dates[5], index: 5, candle: null, amount: null, ma5: null, ma10: null });
    expect(rows[10]).toMatchObject({ ma5: 9, ma10: null });
    expect(rows[15]).toMatchObject({ ma5: 14, ma10: 11.5 });
    expect(continuousMeans(rows, "ma5").map(run => run.length)).toEqual([1, 6]);
  });

  it("开高低残缺或不合理时不画蜡烛，零成交额不当作缺失", () => {
    const a = stock("A", [10, 12, 14, 15]);
    a.bars[0]!.high = 9;
    a.bars[1]!.amount_yi = -3;
    a.bars[1]!.open = null;
    a.bars[2]!.low = Number.NaN;
    const rows = dailyRows(a, dates, 3);
    expect(rows.map(row => !!row.candle)).toEqual([false, false, false, true]);
    expect(rows.map(row => row.amount)).toEqual([0, null, 0, 0]);
  });

  it("日期非法或重复时不把错误顺序传给图表", () => {
    const a = stock("A", [1, 2]);
    expect(dailyRows(a, [dates[0], dates[0]], 1)).toEqual([]);
    expect(dailyRows(a, ["2026-02-29"], 0)).toEqual([]);
  });
});

describe("双股对照", () => {
  it("使用相同基准和逐日收盘回撤，悬停日前不计入其后高低点", () => {
    const a = stock("A", [100, 4, 8, 6, 12, 3, 4]);
    const b = stock("B", [4, 8, 12, 8, 8, 10, 16]);
    const rows = comparisonRows(a, b, dates, 6, 5);
    expect(rows.map(r => r.index)).toEqual([1, 2, 3, 4, 5, 6]);
    expect(rows[0].pair[0].value).toBe(0);
    expect(rows[2].pair[0]).toEqual({ value: 50, worst: -25, close: 6 });
    expect(rows[5].pair[0].worst).toBe(-75);
    expect(rows[5].pair[1].value).toBe(100);
    expect(rows[5].pair[1].worst).toBeCloseTo(-100 / 3);
  });

  it("不足两个可比交易日、同一标的、错位或中间缺价时不冒充完整对照", () => {
    const a = stock("A", [1, 2, 3]);
    const b = stock("B", [3, 4, 5]);
    expect(comparisonRows(a, b, dates, 0, 5)).toEqual([]);
    expect(comparisonRows(a, a, dates, 2, 5)).toEqual([]);
    expect(comparisonRows(a, b, dates.slice(0, 2), 2, 5)).toEqual([]);
    for (const value of [null, 0, -2, Infinity, NaN]) {
      expect(comparisonRows(a, stock("C", [3, value, 4]), dates, 2, 5)).toEqual([]);
    }
  });

  it("两种视图均不读取回放日之后的行情", () => {
    const a = stock("A", [4, 7, 8]);
    Object.defineProperty(a.bars, 2, { get() { throw Error("读到了未来行情"); } });
    expect(dailyRows(a, dates, 1)).toHaveLength(2);
    expect(comparisonRows(a, stock("B", [1, 2]), dates, 1, 10)).toHaveLength(2);
  });

  it("百分比保留涨跌符号，隐藏负零和无效数值", () => {
    expect(percent(2)).toBe("+2.00%");
    expect(percent(-.00001)).toBe("0.00%");
    expect(percent(null)).toBe("—");
    expect(price(Infinity)).toBe("—");
  });
});

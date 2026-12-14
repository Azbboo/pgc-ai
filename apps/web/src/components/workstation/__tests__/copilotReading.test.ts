import { describe, expect, it } from "vitest";
import { nextSession } from "@/lib/domesticSession";
import { copilotReading } from "../copilotReading";

function quote(count = 20) {
  let date = "2026-02-27";
  const bars = Array.from({ length: count }, (_, i) => ({
    iso: (date = nextSession(date)!),
    hasTrades: true,
    turnoverKnown: true,
    o: i + 1.5,
    h: i + 3,
    l: i + 1,
    c: i + 2,
    prev: i + 1,
    turnoverYi: i + 1,
  }));
  return {
    symbol: "600519.SH",
    period: "day" as const,
    is_closed_final: true,
    data_origin: "offline",
    latest_trade_date: bars.at(-1)?.iso,
    bars,
  };
}

describe("个股副驾驶日线解读", () => {
  it("同股同日计算均线、成交额和区间相对位置", () => {
    const q = quote();
    const data = copilotReading(q.symbol, q)!;
    expect(data).toMatchObject({
      headline: "高开走强，收于20日线上方",
      offset: 82.61,
      low: 1,
      high: 22,
      ma5: 19,
      ma10: 16.5,
      ma20: 11.5,
      last5: 18,
      change: 5,
      priorAmount: 17,
      amountChange: 5.26,
      amountToMean: 17.65,
    });
    expect(data.position).toBeCloseTo((100 * 20) / 21);
  });

  it("不混用其他股票、周期、日期和失效报价", () => {
    const q = quote();
    expect(copilotReading(q.symbol, null)).toBeNull();
    expect(copilotReading("300750.SZ", q)).toBeNull();
    expect(copilotReading(q.symbol, { ...q, period: "week" })).toBeNull();
    expect(copilotReading(q.symbol, { ...q, latest_trade_date: "2026-03-21" })).toBeNull();
    expect(copilotReading(q.symbol, { ...q, data_origin: "unavailable" })).toBeNull();
    expect(copilotReading(q.symbol, quote(0))).toBeNull();
    q.bars[19].c = Infinity;
    expect(copilotReading(q.symbol, q)).toBeNull();
  });

  it("未收盘不能比较全天成交额，也不能称为收盘价", () => {
    const q = quote();
    q.is_closed_final = false;
    q.data_origin = "live";
    const result = copilotReading(q.symbol, q)!;
    expect(result.headline).not.toContain("收");
    expect(result.amountChange).toBeNull();
    expect(result.amountToMean).toBeNull();
  });

  it("历史不完整时只取尾端有效区间，不借用更早数据补齐均线", () => {
    const q = quote();
    q.bars[13].o = NaN;
    expect(copilotReading(q.symbol, q)).toMatchObject({ count: 6, span: 5, ma10: null, ma20: null });
    q.bars[18].iso = q.bars[19].iso;
    expect(copilotReading(q.symbol, q)).toMatchObject({ count: 1, span: null, ma5: null });
  });

  it("零分母和不变区间不产生虚构百分比", () => {
    const q = quote(1);
    Object.assign(q.bars[0], { o: 5, h: 5, l: 5, c: 5, prev: 0, turnoverYi: 0 });
    expect(copilotReading(q.symbol, q)).toMatchObject({
      position: null,
      amount: null,
      change: null,
      amountChange: null,
      amountToMean: null,
    });
  });

  it("昨收与相邻日线不一致时显式区分口径", () => {
    const q = quote();
    q.bars[19].prev = 22;
    expect(copilotReading(q.symbol, q)).toMatchObject({ differentBasis: true, change: -4.55 });
  });
});

it("整天中断、停牌和缺成交额时不跨日补值", () => {
  const q = quote();
  q.bars.splice(15, 1);
  expect(copilotReading(q.symbol, q)).toMatchObject({ count: 4, ma5: null, amountToMean: null });
  q.bars.at(-2)!.turnoverKnown = false;
  expect(copilotReading(q.symbol, q)?.amountChange).toBeNull();
  q.bars.at(-2)!.hasTrades = false;
  expect(copilotReading(q.symbol, q)?.count).toBe(1);
  q.bars.at(-1)!.hasTrades = false;
  expect(copilotReading(q.symbol, q)).toBeNull();
});

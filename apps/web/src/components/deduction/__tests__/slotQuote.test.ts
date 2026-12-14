import { describe, expect, it } from "vitest";
import type { PositionSlot } from "@/types/core";
import { difference, slotQuote } from "../slotQuote";

const slot = {
  symbol: "600410.SH",
  trig: 10,
  stop: 9,
  target: 11,
  quote_day: "2026-12-04",
  live_price: 10.25,
  live_chg_pct: null,
} as PositionSlot;
const now = new Date("2026-12-07T01:55:00Z");
const tick = {
  symbol: slot.symbol,
  trade_date: "2026-12-07",
  synced_at: "2026-12-07T01:54:12Z",
  price: 12,
  pct_chg: 5,
  vwap: null,
};

describe("核心计划行情口径", () => {
  it("盘中报价失去时效时只用已注明日期的有效快照", () => {
    expect(slotQuote(slot, tick, now)).toMatchObject({
      status: "target",
      quote: { price: 12, current: true },
    });
    const old = { ...tick, synced_at: "2026-12-07T01:30:00Z" };
    expect(slotQuote(slot, old, now)).toMatchObject({
      status: "near",
      quote: { price: 10.25, current: false, change: null },
    });
    expect(slotQuote({ ...slot, quote_day: null }, old, now).status).toBe("missing");
    expect(slotQuote({ ...slot, quote_day: "2026-12-07" }, undefined, now).status).toBe("missing");
  });
  it("显示越过边界的真实位置，价位不完整不推断触及", () => {
    const mark = slotQuote({ ...slot, live_price: 8 }, undefined, now);
    expect(mark.status).toBe("stop");
    expect(mark.position(8)).toBe(0);
    expect(mark.position(11)).toBe(100);
    expect(slotQuote({ ...slot, stop: 0 }, tick, now).status).toBe("incomplete");
    expect(slotQuote({ ...slot, trig: 12 }, tick, now).position(11)).toBeNull();
    expect(difference(null, 1)).toBeNull();
    expect(difference(1, 0)).toBeNull();
  });
});

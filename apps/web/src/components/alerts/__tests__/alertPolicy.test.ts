import { describe, it, expect } from "vitest";
import { parseRulePhrase } from "../rulePhrase";
import { allowsInterruption } from "../memberAlerts";
import { latestThesis } from "@/components/trade/reviewMetrics";
import type { Fill } from "@/components/trade/journal";

describe("盯盘确认与打断", () => {
  const read = (v: string) => parseRulePhrase(v, "600519.SH", "贵州茅台");
  it("requires a single unambiguous condition on the selected stock", () => {
    expect(read("如果贵州茅台跌破 1200.50 元，提醒我")).toEqual({ price: "1200.50", type: "PRICE_BELOW" });
    expect(read("600519.sh量比达到３倍")).toEqual({ price: "3", type: "VOL_SPIKE" });
    expect(read("涨幅超过 5％")).toEqual({ price: "5", type: "PCT_SURGE" });
    for (const v of [
      "其他股票跌破10",
      "涨幅-3%",
      "止损0元",
      "跌破 1,200",
      "跌破1.123",
      "涨到20或跌破10",
      "1e3",
    ])
      expect(read(v)).toBeNull();
  });
  it("never interrupts for ordinary news or hidden data", () => {
    expect(allowsInterruption({ priority: 1, interrupt: true }, false, "CN_A")).toBe(true);
    for (const n of [1, 2, 3, 4]) {
      expect(allowsInterruption({ priority: n, interrupt: true }, true, "CN_A")).toBe(false);
      expect(allowsInterruption({ priority: n, interrupt: false }, false, "CN_A")).toBe(false);
    }
    expect(allowsInterruption({ priority: 3, interrupt: true }, false, "CN_A")).toBe(false);
  });
  it("uses the latest review, independent of fill order", () => {
    const latest = { review_seq: 9, thesis: "invalid" } as Fill;
    const earlier = { review_seq: 6, thesis: "valid" } as Fill;
    expect(latestThesis([latest, earlier, {} as Fill])).toBe(latest);
  });
});

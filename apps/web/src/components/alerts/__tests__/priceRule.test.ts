import { describe, expect, it } from "vitest";
import { conflict, isEnabled, ruleComparison, validThreshold } from "../priceRule";
import { parseRulePhrase } from "../rulePhrase";
import type { MonitorRule } from "@/types/core";

const one = {
  symbol: "600410.SH",
  name: "华胜天成",
  rule_id: "one",
  rule_type: "PRICE_BELOW",
  rule_label: "到价",
  threshold: 12.22,
  live_price: 27.5,
  live_pct: 0,
  dist_pct: null,
  note: "",
  enabled: true,
  last_triggered_at: null,
} satisfies MonitorRule;

describe("单股条件预览", () => {
  const read = (s: string) => parseRulePhrase(s, one.symbol, one.name);
  it("accepts a single exact range and rejects ambiguous digits and other symbols", () => {
    expect(read("请帮我盯住华胜天成，价格回落至 １２.２２ 元时提醒我！")).toEqual({
      type: "PRICE_BELOW",
      price: "12.22",
    });
    expect(read("600410 防守线设在 10.50 元")).toEqual({ type: "STOP_LOSS", price: "10.50" });
    expect(read("帮我在华胜天成上涨至15的时候，通知我一下")).toEqual({ type: "PRICE_ABOVE", price: "15" });
    for (const bad of [
      "跌破1 2",
      "量比超过3倍或涨幅超过5%",
      "价格 12.22",
      "600411下穿10.11",
      "跌破1。2",
      "跌破10，卖出",
      "600410跌到10.000",
      "突破999999.1",
    ])
      expect(read(bad)).toBeNull();
    for (const s of ["-1", "0", "1e2", "Infinity", "12,11", "1.111", "1.", "0.001"])
      expect(validThreshold(s)).toBe(false);
  });
  it("uses the available mark as the baseline, with explicit units and no inferred execution", () => {
    expect(ruleComparison(one)).toEqual({ mark: "27.50元", gap: "还需跌 55.56%" });
    expect(ruleComparison({ ...one, rule_type: "PRICE_ABOVE", threshold: 33 }).gap).toBe("还需涨 20.00%");
    expect(ruleComparison({ ...one, rule_type: "VOL_SPIKE", threshold: 2, live_vol: 1.11 }).gap).toBe(
      "还差 0.89 倍"
    );
    expect(ruleComparison({ ...one, rule_type: "PCT_SURGE", threshold: 1.15, live_pct: -0.22 }).gap).toBe(
      "还差 1.37 个百分点"
    );
    expect(ruleComparison({ ...one, threshold: 27.5 }).gap).toBe("快照符合条件");
    for (const value of [0, null, NaN, Infinity])
      expect(ruleComparison({ ...one, live_price: value })).toEqual({ mark: "价格待核", gap: "" });
  });
  it("treats quota and version pauses separately from user edits", () => {
    expect(isEnabled({ ...one, plan_stale: true })).toBe(false);
    expect(isEnabled({ ...one, over_limit_paused: true })).toBe(false);
    expect(conflict([{ ...one, enabled: false }], one.symbol, "PRICE_BELOW", 12.22)).toContain("暂停");
    expect(conflict([one], one.symbol, "STOP_LOSS", 12.22)).toBe("");
  });
});

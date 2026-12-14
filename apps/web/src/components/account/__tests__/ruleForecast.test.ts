import { describe, expect, it } from "vitest";
import type { ApiRunningRule } from "@pgc-ai/api-contract";
import { condition, moveRule, rulePreview } from "../ruleForecast";
import { fmtDateStr } from "../membershipTime";

const stock: ApiRunningRule = {
  rule_id: "a",
  symbol: "600000.SH",
  kind: "PRICE_BELOW",
  threshold: 10,
  inactive: null,
  expires: null,
  name: "观察",
};
const option: ApiRunningRule = {
  ...stock,
  rule_id: "b",
  kind: "OPTION_IV_ABOVE",
  threshold: 0.44,
  expires: "2027-01-03T05:00:00Z",
};
const period = { plan: "基础", at: null, cap: 1 };
describe("监控顺序与接续日期", () => {
  it("试排不改变原顺序，名额恢复时保留全部可用规则", () => {
    const rows = [stock, option];
    const next = moveRule(rows, 1, 0);
    expect(rulePreview(rows, period).states.get("a")).toBe("运行");
    expect(rulePreview(next, period).states.get("a")).toBe("超额暂停");
    expect(rulePreview(next, { ...period, cap: null })).toMatchObject({ live: 2, paused: 0 });
    expect(moveRule(rows, 0, -1)).toBe(rows);
  });
  it("合约到期和手动停用的规则不占预估名额", () => {
    const forecast = rulePreview([option, stock], { ...period, at: "2027-01-03T13:00:00+08:00" });
    expect(forecast.states.get("b")).toBe("合约已到期");
    expect(forecast.states.get("a")).toBe("运行");
    expect(forecast.paused).toBe(0);
    expect(rulePreview([{ ...stock, inactive: "已手动暂停" }], period).live).toBe(0);
  });
  it("展示实际阈值和统一时区", () => {
    expect(condition(stock)).toContain("10.00 元");
    expect(condition(option)).toContain("44%");
    expect(fmtDateStr("2027-04-22T06:00:05")).toBe(fmtDateStr("2027-04-22T14:00:05+08:00"));
  });
});

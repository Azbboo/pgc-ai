import { it, expect, describe } from "vitest";
import { stockRequest } from "../stockIntents";

describe("键盘动作", () => {
  it("recognizes only explicit actions with code or name", () => {
    expect(stockRequest("600519写预案")).toEqual({ intent: "plan", keyword: "600519" });
    expect(stockRequest("研究 贵州茅台")).toEqual({ intent: "research", keyword: "贵州茅台" });
    expect(stockRequest("设提醒：600410")).toEqual({ intent: "alert", keyword: "600410" });
    expect(stockRequest("比较 g z m t")).toEqual({ intent: "compare", keyword: "g z m t" });
    for (const text of ["研究院", "计划", "提醒", "个股研究", "贵州茅台"])
      expect(stockRequest(text).intent).toBeNull();
  });
});

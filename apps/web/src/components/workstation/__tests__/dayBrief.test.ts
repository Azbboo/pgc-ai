import { describe, expect, it } from "vitest";
import type { Journal, Plan } from "@/components/trade/journal";
import type { RollingDayPulse } from "@/types/core";
import { decisionSource, stockFromLink } from "@/lib/decisionSource";
import { chinaClock, personalBrief, readPulse, startView } from "../dayBrief";
import { minuteSegments } from "../MinuteChart";

describe("看盘首页", () => {
  it("按上海时间选择首次打开的视图，固定偏好优先", () => {
    const auction = new Date("2026-11-23T01:15:00Z");
    expect(startView("session", auction)).toMatchObject({ watchPanel: "chart", leftTab: "auction" });
    expect(startView("overview", auction)).toEqual({ watchPanel: "overview" });
    expect(startView("session", new Date("2026-11-23T01:30:00Z"))).toEqual({ watchPanel: "chart" });
    expect(startView("session", new Date("2026-11-23T03:30:00Z"))).toEqual({ watchPanel: "overview" });
    expect(chinaClock(new Date("2026-11-20T16:05:00Z"))).toEqual({ day: "2026-11-21", phase: "周末" });
  });
  it("真实零值与未获取的数字分开，昨日成交额为零不计算比例", () => {
    const day = { iso: "2026-11-23", zt: 0, dt: 0, amtYi: 25, missingFields: ["dt"] } as RollingDayPulse;
    expect(readPulse(day, { iso: "2026-11-20", amtYi: 0 } as RollingDayPulse)).toBe("0 家涨停");
    expect(readPulse(day, { iso: "2026-11-20", amtYi: 50 } as RollingDayPulse)).toContain("减少 50.0%");
    expect(readPulse(day, { iso: "2026-11-19", amtYi: 50 } as RollingDayPulse)).not.toContain("较前日");
    expect(readPulse()).toContain("等待");
  });
  it("排除模拟持仓，先列出已跌破防守价的计划", () => {
    const plans = ["等待", "跌破防守"].map((status, id) => ({
      status,
      symbol: "600519.SH",
      id: String(id),
    })) as Plan[];
    const paper = { account: "paper", positions: [{ symbol: "600519.SH" }] } as Journal;
    expect(personalBrief(paper, plans, []).map((row) => row.id)).toEqual(["1", "0"]);
  });
  it("原判断已失效时即使盈亏为零也提示，平仓重买不沿用上轮判断", () => {
    const symbol = "600519.SH";
    const journal = {
      account: "actual",
      as_of: "2026-11-23",
      positions: [{ symbol, close: 100, unrealized: 0 }],
      fills: [{ symbol, seq: 1, at: "2026-11-19", side: "buy", quantity: 10, thesis: "invalid" }],
    } as Journal;
    expect(personalBrief(journal, [], [])[0]).toMatchObject({
      priority: 0,
      link: "/trade?tab=risk&book=main&focusStock=600519.SH",
    });
    const first = journal.fills[0];
    journal.fills.push(
      { ...first, seq: 2, side: "sell", at: "2026-11-20" },
      { ...first, seq: 3, thesis: "", at: "2026-11-23" }
    );
    expect(personalBrief(journal, [], [])[0].text).not.toContain("失效");
  });
  it("仅把完整代码与当日筛选依据带入对应的股票研究", () => {
    const params = new URLSearchParams(
      "source=theme&day=2026-11-23&symbol=600519.sh&sector=123&level=INDUSTRY"
    );
    expect(stockFromLink(params)).toBe("600519.SH");
    expect(decisionSource(params, "600519.SH").sourceHref).toBe(
      "/theme?day=2026-11-23&sector=123&level=INDUSTRY"
    );
    expect(decisionSource(params, "000001.SZ")).toEqual({});
    params.set("day", "2026-02-30");
    expect(decisionSource(params, "600519.SH")).toEqual({});
    params.set("symbol", "600519");
    expect(stockFromLink(params)).toBe("");
  });
  it("分时图在缺失时段和午休处断开，忽略非交易时段和无效报价", () => {
    const points = [
      "09:29",
      "09:30",
      "09:31",
      "09:31",
      "09:33",
      "11:30",
      "11:31",
      "13:00",
      "13:01",
      "15:01",
    ].map((time) => ({ time, price: 10, vwap: time === "13:01" ? 0 : 10, volRatio: null, pct: null }));
    expect(minuteSegments("2026-11-23", points).map((g) => g.map((p) => p.bar.time))).toEqual([
      ["09:30", "09:31"],
      ["09:33"],
      ["11:30"],
      ["13:00"],
    ]);
  });
});

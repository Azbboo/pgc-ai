import { describe, expect, it } from "vitest";
import type { ApiOpeningBook } from "@pgc-ai/api-contract";
import { auctionRefresh, openingRefresh, planSymbols } from "../auctionPlan";

const at = (time: string, date = "2026-12-04") => new Date(date + "T" + time + ":00+08:00");
describe("竞价前的预期", () => {
  it("只使用该日的已确认版本，缺少回看依据时不作计划外判断", () => {
    const source: ApiOpeningBook = {
      day: "2026-12-04",
      cutoff: "2026-12-04T01:15:00Z",
      phase: "ended",
      checked: 0,
      items: [],
    };
    expect(planSymbols(null)).toBeNull();
    expect(planSymbols({ ...source, phase: "closed" })).toBeNull();
    expect(planSymbols({ ...source, phase: "unknown" })).toBeNull();
    expect(planSymbols(source)?.size).toBe(0);
    const item: ApiOpeningBook["items"][0] = {
      symbol: "600519.sh",
      plan_id: "a",
      confirmed_at: "2026-12-03T06:00:00Z",
      generation: 1,
      name: "贵州茅台",
      goal: "核实预期",
      price: null,
      source: "missing",
      position: "waiting",
      difference_pct: null,
      main: { label: "观察", conditions: ["业绩披露"], response: "核查利润" },
      invalidation: "披露完成",
    };
    expect([...planSymbols({ ...source, items: [item, { ...item, plan_id: "b" }] })!]).toEqual(["600519.SH"]);
  });
  it("竞价转场前开始追踪，给开盘资料五分钟补齐，回看不自动刷新", () => {
    expect(openingRefresh("2026-12-04", at("09:14"))).toBe(15000);
    expect(openingRefresh("2026-12-04", at("09:35"))).toBe(false);
    expect(openingRefresh("2026-12-03", at("09:18"))).toBe(false);
    for (const time of ["09:14", "09:15", "09:25", "09:29"]) expect(auctionRefresh(at(time))).toBe(10000);
    for (const time of ["09:30", "09:34"]) expect(auctionRefresh(at(time))).toBe(15000);
    for (const time of ["09:35", "11:30", "12:59", "15:04"]) expect(auctionRefresh(at(time))).toBe(30000);
    for (const time of ["09:13", "11:31", "12:58", "15:05"]) expect(auctionRefresh(at(time))).toBe(60000);
    expect(auctionRefresh(at("09:20", "2026-10-01"))).toBe(60000);
  });
});

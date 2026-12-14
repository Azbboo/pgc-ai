import { describe, expect, it } from "vitest";
import { resolveEntry, sameEntries, entryRevision } from "../planBindings";
import { concentration, cycleHistory, executionDifference } from "../reviewMetrics";
import {
  amount,
  collectPlans,
  reviewed,
  tradeReplayHref,
  tradeTime,
  recordPlanHref,
  requestedPlan,
  type Fill,
  type Plan,
  type Position,
} from "../journal";

const stock = { symbol: "600410.SH", name: "测试标的" };
const candidate = {
  ...stock,
  id: "pool:id",
  source: "研究",
  low: 10,
  high: 12,
  stop: 9,
  target: 14,
  version: "1",
  goal: "观察依据",
  status: "已触发",
} as Plan;
const slot = { ...candidate, id: "slot:1", status: "到达区间" };
const buy = { ...stock, plan: "pool:id", plan_version: "1", side: "buy", quantity: 100 } as Fill;

describe("我的交易", () => {
  it("金额小于显示精度时不显示负零", () => {
    expect(amount(-0)).toBe("0.00");
    expect(amount(-0.0049)).toBe("0.00");
    expect(amount(-0.005)).toBe("-0.01");
    expect(amount(-0.0049, false, 4)).toBe("-0.0049");
  });
  it("共用入口按原标识、版本和股票核对，旧版记账链接不会被重定向", () => {
    const ref = { id: slot.id, version: slot.version, source: slot.source };
    const plan = {
      ...slot,
      id: "book:1",
      version: "book1",
      shared_entries: [ref],
      book: { revision: 1 },
    } as Plan;
    const source = { ...slot, bound_to: plan.id };
    expect(resolveEntry([plan, source], slot.id, slot.symbol)).toBe(plan);
    expect(resolveEntry([plan, { ...source, version: "new" }], slot.id, slot.symbol)).toBeUndefined();
    expect(resolveEntry([plan, source], slot.id, "600411.SH")).toBeUndefined();
    expect(resolveEntry([plan, slot], slot.id, slot.symbol)).toBe(slot);
    const get = (suffix: string) =>
      requestedPlan([plan], new URLSearchParams("record=" + slot.symbol + suffix));
    expect(get("&slot=1")).toBe(plan);
    expect(get("&slot=2")).toBeUndefined();
    expect(get("&slot=1&version=" + slot.version)).toBeUndefined();
    expect(get("&slot=1&version=" + plan.version)).toBeUndefined();
    expect(get("&slot=1&plan=1")).toBeUndefined();
    expect(sameEntries([ref], [{ ...ref, version: "2" }])).toBe(false);
    expect(entryRevision([plan, source])).toBe(entryRevision([source, { ...plan, status: "触及目标" }]));
    expect(entryRevision([plan, source])).not.toBe(entryRevision([plan, slot]));
  });
  it("opens the Shanghai fill day without exposing private account data or the review date", () => {
    const mistake = {
      ...buy,
      at: "2026-11-30T00:03",
      account: "actual",
      price: 12.77,
      seq: 42,
      note: "个人记录",
      mistake: "timing",
      created_at: "2026-12-01T17:00",
    };
    expect(tradeReplayHref(mistake)).toBe("/replay?focus=600410.SH&day=2026-11-30");
    expect(tradeReplayHref({ symbol: "920001.BJ", at: "2026-12-03T11:30" })).toBe(
      "/replay?focus=920001.BJ&day=2026-12-03"
    );
  });
  it("requires the selected plan version after linking from the chart", () => {
    for (const sample of [candidate, slot, { ...candidate, id: "book:abcdefgh" }]) {
      const link = new URL(recordPlanHref(sample), "http://localhost");
      expect(requestedPlan([sample], link.searchParams)).toBe(sample);
      expect(requestedPlan([{ ...sample, version: "other" }], link.searchParams)).toBeUndefined();
      expect(link.searchParams.has("price")).toBe(false);
    }
  });
  it("does not replace invalid dates or foreign instruments with default data", () => {
    for (const at of ["", "2026-02-30T13:00", "2026-10-30T25:00", "2026-10-30T13:00&extra=1"]) {
      expect(tradeReplayHref({ ...stock, at })).toBeNull();
    }
    for (const symbol of ["", "AAPL", "600410.SH&quantity=100"]) {
      expect(tradeReplayHref({ symbol, at: "2026-12-02T09:30" })).toBeNull();
    }
  });
  it("includes active research and core plans without converting quotes into fills", () => {
    const rows = collectPlans([candidate, slot]);
    expect(rows.map((p) => p.status)).toEqual(["已触发", "到达区间"]);
    expect(rows.map((p) => p.id)).toEqual(["pool:id", "slot:1"]);
    expect(rows[0]).not.toHaveProperty("price");
  });
  it("limits linked execution counts to supplied journal and symbol", () => {
    expect(collectPlans([candidate, slot], [buy]).map((p) => p.status)).toEqual(["已记买入", "到达区间"]);
    expect(collectPlans([candidate], [buy, { ...buy, side: "sell" }])[0].status).toBe("关联已平仓");
    expect(collectPlans([candidate], [{ ...buy, symbol: "000001.SZ" }])[0].status).toBe("已触发");
  });
  it("does not count superseded or unversioned records against another plan", () => {
    const fills = [
      { ...buy, plan_version: "2" },
      { ...buy, plan_version: undefined },
    ];
    expect(collectPlans([candidate], fills)[0].linked).toBeUndefined();
    expect(collectPlans([candidate], [buy])[0].linked).toBe(1);
    expect(candidate.status).toBe("已触发");
  });
  it("does not guess which plan to link when the recorded source cannot be located", () => {
    const get = (extra: string) =>
      requestedPlan([candidate, slot], new URLSearchParams("record=600410.SH" + extra));
    expect(get("&pool_id=id")).toBe(candidate);
    expect(get("&slot=1")).toBe(slot);
    for (const invalid of ["", "&slot=2", "&pool_id=old", "&slot=1&pool_id=id"])
      expect(get(invalid)).toBeUndefined();
  });
  it("compares the immutable recorded terms and never infers a self-assessment from P/L", () => {
    const row = { ...buy, plan_snapshot: candidate, price: 12.25 };
    expect(executionDifference(row)).toBe("买入价高于区间上沿 0.2500 元");
    expect(executionDifference({ ...row, price: 10 })).toBe("买入价在观察区间内");
    expect(executionDifference({ ...row, side: "sell", price: 8 })).toBe("卖出价在防守价或以下");
    expect(executionDifference({ ...row, plan_snapshot: { goal: "旧", source: "核心" } })).toBeNull();
    expect(executionDifference({ ...row, plan_snapshot: { ...candidate, high: null } })).toBeNull();
    expect(reviewed({ ...row, thesis: "invalid" })).toBe(true);
    expect(reviewed({ ...row, success: true })).toBe(true);
  });
  it("separates re-entry, same-minute fills, partial sales and other stocks", () => {
    const start = { ...buy, seq: 1, at: "2025-03-01T09:40" };
    const sell = { ...start, side: "sell" as const, quantity: 50, realized: -6 };
    const rows = cycleHistory([
      start,
      { ...start, seq: 2, symbol: "000001.SZ" },
      { ...sell, seq: 3 },
      { ...sell, seq: 4, realized: 4 },
      { ...start, seq: 5 },
    ]);
    expect(rows.map((x) => [x.rows.map((f) => f.seq), x.quantity, x.realized])).toEqual([
      [[5], 100, null],
      [[1, 3, 4], 0, -2],
      [[2], 100, null],
    ]);
  });
  it("keeps unknown industries in the denominator, unpriced stock suppresses total valuation", () => {
    const row = { ...stock, cost: 25, industry: "软件", close: 1.5, valuation: 30 } as Position;
    const result = concentration([
      row,
      { ...row, symbol: "000001.SZ" },
      { ...row, symbol: "000002.SZ", cost: 50, industry: null, close: null },
    ]);
    expect(result.industries[0].stocks).toHaveLength(2);
    expect(result.unknown).toBe(1);
    expect(result.share(result.industries[0].cost)).toBe(50);
    expect(result.coverage).toBe(50);
    expect(result.valuation).toBeNull();
    expect(concentration([]).coverage).toBeNull();
    expect(concentration([row]).valuation).toBe(30);
  });
  it("treats a personal reflection or mistake as a review, regardless of result", () => {
    expect(reviewed({ ...buy, realized: -5 })).toBe(false);
    expect(reviewed({ ...buy, realized: 5, mistake: "timing" })).toBe(true);
    expect(reviewed({ ...buy, discipline: "adapted" })).toBe(true);
  });
  it("formats Shanghai local dates and never leaks invalid or hidden amounts", () => {
    expect(tradeTime(new Date("2025-08-01T16:01:00Z"))).toBe("2025-08-02T00:01");
    expect(amount(null)).toBe("—");
    expect(amount(Number.NaN)).toBe("—");
    expect(amount(Infinity)).toBe("—");
    expect(amount(2345, true)).toBe("••••");
  });
});

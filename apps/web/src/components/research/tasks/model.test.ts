import { afterEach, describe, expect, it } from "vitest";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";
import { useAdvisorThreads, patchThread } from "@/stores/advisorThreads";
import { QueryClient } from "@tanstack/react-query";
import { onChart } from "@/hooks/useStudy";
import { chartQuoteKey } from "@/lib/klineHelpers";
import type { UniversalKlineResponse } from "@/types/terminal";
import { inspectRange, nextDays, validRange } from "@/components/workstation/RangeStudy";
import { asISO, invalid, local, seed } from "./model";
import { referenceParts } from "./Citations";
import { coverage, verify } from "./Review";
import type { Estimate, Job } from "./model";

const original = useTerminalStore.getState();
const auth = useAuthStore.getState();
const code = "600410.SH";
const other = "600519.SH";
const sample = () => seed({ symbols: [code], focus: code, question: "测试核验", intent: "deep" }, other);

afterEach(() => {
  useAuthStore.setState(auth);
  useTerminalStore.setState(original);
});

describe("research workspace handoffs", () => {
  it("only links inline references to the same version's actual sources", () => {
    const src = { index: 1, text: "本人资料", source: "复核", when: null };
    const other = { ...src, index: 3 };
    expect(referenceParts("结论[1]与【3，1、3】；缺〔2〕", [other, src])).toEqual([
      "结论",
      [src],
      "与",
      [other, src],
      "；缺",
      "〔2〕",
      "",
    ]);
    expect(referenceParts("过去[1,2]，现状[3]", [src]).join("")).toBe("过去[1,2]，现状[3]");
  });
  it("preserves the explicit target and starts with no spending or recurring authority", () => {
    const p = sample();
    expect(p.scope).toMatchObject({
      symbols: [code],
      depth: "deep",
      provider: "rules",
      materials: [],
      memories: [],
    });
    expect(p).toMatchObject({ budget: 0, frequency: "once", limit: 1 });
    expect(invalid(p)).toBe("");
    expect(invalid({ ...p, budget: -1 })).toContain("费用");
    expect(invalid({ ...p, limit: 0 })).toContain("次数");
    expect(invalid({ ...p, stop: "matched" })).toContain("方法");
  });
  it("keeps absolute deadlines consistent across time zones", () => {
    const wall = "2026-01-01T00:15";
    expect(local("2025-12-31T16:15:00Z")).toBe(wall);
    expect(local(asISO(wall))).toBe(wall);
    expect(invalid({ ...sample(), expires: "not-a-time" })).toContain("截止");
  });
  it("reorders clicks, restarts the selection and refuses repeated execution on frozen evidence", () => {
    const days = nextDays(["2026-12-04"], "2026-11-09");
    expect(days).toEqual(["2026-11-09", "2026-12-04"]);
    expect(validRange(days)).toBe(true);
    expect(validRange(["2025-10-03", days[1]])).toBe(false);
    expect(nextDays(days, "2026-12-01")).toEqual(["2026-12-01"]);
    const p = sample();
    p.scope.to_day = days[1];
    p.scope.from_day = days[0];
    expect(invalid({ ...p, frequency: "daily" })).toContain("单次");
    p.scope.to_day = null;
    expect(invalid(p)).toContain("起点");
  });
  it("accounts for earlier authorized expenditure before allowing a change", () => {
    const job = { finished: 2, spent: 6 } as Job;
    const estimate = { issue: null, cost: 5 } as Estimate;
    expect(verify(sample(), estimate, job)).toContain("次数");
    expect(verify({ ...sample(), limit: 3, budget: 10 }, estimate, job)).toContain("费用");
    expect(verify({ ...sample(), limit: 3, budget: 11 }, estimate, job)).toBe("");
  });
  it("never clears the lock to submit a question about another stock", () => {
    useTerminalStore.setState({ lockedCopilotSymbol: code });
    original.openFullWatch(other, { rightTab: "copilot", question: "核对价格" });
    expect(useTerminalStore.getState()).toMatchObject({
      lockedCopilotSymbol: code,
      activeSymbol: other,
      questionSymbol: other,
    });
    original.consumePendingAgentQuestion();
    expect(useTerminalStore.getState().questionSymbol).toBeNull();
  });
  it("keeps symbol threads isolated and ignores late replies after switching account", () => {
    type Identity = NonNullable<typeof auth.authUser>;
    useAuthStore.setState({ authUser: { user_id: "first" } as Identity });
    patchThread("first", code, (t) => ({ ...t, draft: "本轮" }));
    patchThread("first", other, (t) => ({ ...t, draft: "另一个标的" }));
    expect(useAdvisorThreads.getState().items[code].draft).toBe("本轮");
    useAuthStore.setState({ authUser: { user_id: "second" } as Identity });
    patchThread("first", code, (t) => ({ ...t, draft: "旧记录" }));
    expect(useAdvisorThreads.getState().items).toEqual({});
  });
});

describe("看盘研究口径", () => {
  const days = ["2026-12-03", "2026-12-04"];
  const quote = {
    symbol: code,
    period: "day",
    data_origin: "live",
    adj_applied: false,
    bars: days.map((iso) => ({
      iso,
      o: 13,
      h: 14,
      l: 11,
      c: 12,
      hasTrades: true,
    })),
  } as UniversalKlineResponse;
  it("只传当前主图实际应用的周期与复权", () => {
    const client = new QueryClient();
    useTerminalStore.setState({
      activeSymbol: code,
      chartLayoutMode: "single",
      klinePeriod: "day",
      klineRange: "6m",
      klineAdjustMode: "qfq",
    });
    expect(onChart(code, client)).toEqual({});
    const key = chartQuoteKey(auth.authUser?.user_id ?? null, code, "day", "6m", "qfq");
    client.setQueryData(key, quote);
    expect(onChart(code, client)).toEqual({ period: "日线", adjustment: "未复权" });
    client.setQueryData(key, { ...quote, adj_applied: true });
    expect(onChart(code, client)).toEqual({ period: "日线", adjustment: "前复权" });
    expect(onChart(other, client)).toEqual({});
    useTerminalStore.setState({ chartLayoutMode: "quad" });
    expect(onChart(code, client)).toEqual({});
    client.clear();
  });
  it("收盘确认、日期、成交都齐全时才启用任务，前复权图不带后续调整的价位", () => {
    const at = (hhmm: string) => new Date("2026-12-04T" + hhmm + ":00+08:00");
    const closed = { ...quote, is_closed_final: true };
    expect(validRange([...days].reverse())).toBe(false);
    expect(inspectRange(closed, days, at("15:04")).excerpt).toBe("");
    expect(inspectRange(quote, days, at("15:06")).excerpt).toBe("");
    expect(inspectRange(closed, days, at("15:05")).excerpt).toContain("未复权日线价 12.00");
    expect(inspectRange({ ...closed, adj_applied: true }, days, at("15:05")).excerpt).not.toContain("12.00");
    const bars = closed.bars.map((row, i) => ({ ...row, hasTrades: !!i }));
    expect(inspectRange({ ...closed, bars }, days, at("15:05")).excerpt).toBe("");
  });
});

it("费用确认分别核算已交付、下一轮和所有剩余轮次，超出次数不出现负数", () => {
  const spec = { ...sample(), frequency: "daily" as const, budget: 10, limit: 5 };
  const prev = { finished: 2, spent: 6 } as Job;
  const price = { cost: 5 } as Estimate;
  expect(coverage(spec, price, prev)).toEqual({ count: 3, remaining: 0, spent: 6, next: 11, needed: 21 });
  expect(coverage({ ...spec, budget: 11 }, price, prev).remaining).toBe(1);
  expect(coverage({ ...spec, budget: 21 }, price, prev).remaining).toBe(3);
  expect(coverage(spec, { cost: 0 } as Estimate, prev).remaining).toBe(3);
  expect(coverage(sample(), price, prev)).toMatchObject({ count: 0, remaining: 0, needed: 6 });
});

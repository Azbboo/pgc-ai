import type { MonitorRule } from "@/types/core";
import type { PlanRecord } from "../planModel";
import { optionsFor } from "../ReminderAssessment";
import { describe, expect, it } from "vitest";
import { amendLevel, fillGroups, selectChartPlan, spreadLabels } from "../../workstation/chartPlanModel";
import { dropScenario, newScenario, planError, planTime, proposal, type Terms } from "../planModel";
import type { Fill, Plan } from "../journal";

const source: Plan = {
  symbol: "600410.SH",
  name: "测试",
  id: "pool:1",
  goal: "需要核对",
  version: "1",
  low: 9,
  high: 10,
  stop: 8,
  target: 11,
  status: "在跟",
  source: "研究",
};
const terms: Terms = {
  ...proposal(source.symbol, source),
  invalidation: "失效依据",
  primary: 1,
  scenarios: ["甲", "乙", "丙"].map((label) => ({
    label,
    low: 9,
    high: 10,
    stop: 8,
    target: 11,
    response: "核对",
    conditions: ["第一项", "第二项"],
  })),
};

describe("预案与日线", () => {
  it("only offers enabled matching reminder levels from the generation being checked", () => {
    const book = { terms, version: "v2", plan_id: "plan", action: "check" } as PlanRecord;
    const link = { plan_id: "plan", plan_version: "v2", field: "stop", scenario: "乙" };
    const r = {
      enabled: true,
      rule_id: "rule",
      threshold: 8,
      plan_link: link,
      symbol: source.symbol,
    } as MonitorRule;
    expect(optionsFor(book, [r])).toEqual([{ rule_id: "rule", threshold: 8, field: "stop" }]);
    for (const patch of [
      { plan_link: { ...link, plan_version: "v1" } },
      { symbol: "600519.SH" },
      { plan_link: { ...link, field: "other" } },
      { threshold: 6 },
      { enabled: false },
      { over_limit_paused: true },
      { plan_stale: true },
    ])
      expect(optionsFor(book, [{ ...r, ...patch }])).toEqual([]);
    expect(optionsFor({ ...book, action: "archive" }, [r])).toEqual([]);
  });
  it("makes a draft without mutating the originating plan or inventing qualitative conditions", () => {
    const draft = proposal("", source);
    expect(draft.scenarios[0].target).toBe(11);
    expect(draft.scenarios[0].conditions).toEqual([""]);
    expect(planError(draft)).toContain("失效");
    expect(newScenario(0).response).toEqual("");
    expect(planTime("bad-date")).toBe("时间待核");
  });
  it("does not allow an out-of-order interval or ambiguous checks", () => {
    expect(planError(terms)).toBe("");
    for (const [k, v] of [
      ["low", 11],
      ["stop", 9],
      ["target", 10],
      ["target", NaN],
      ["high", 0],
    ] as const)
      expect(planError(amendLevel(terms, k, v))).not.toBe("");
    const sample = structuredClone(terms);
    sample.scenarios[2].conditions = ["同一项", " 同一项"];
    expect(planError(sample)).toContain("重复");
    sample.scenarios[2].label = "乙 ";
    expect(planError(sample)).toContain("名称");
  });
  it("only moves the active scenario and preserves its identity on removal", () => {
    const draft = amendLevel(terms, "target", 14.23);
    expect(draft.scenarios.map((s) => s.target)).toEqual([11, 14.23, 11]);
    expect(dropScenario(draft, 0).primary).toBe(0);
    expect(dropScenario(draft, 1).primary).toBe(0);
    expect(dropScenario(draft, 2).primary).toBe(1);
    expect(terms.scenarios[1].target).toBe(11);
  });
  it("isolates other stocks even if a previous selection remains", () => {
    const other = { ...source, symbol: "600411.SH", id: "pool:2" };
    expect(selectChartPlan([source, other], other.symbol, source.id)).toBe(other);
    expect(selectChartPlan([source], other.symbol, null)).toBeUndefined();
    expect(selectChartPlan([other], other.symbol, "book:archived", true)).toBeUndefined();
    const base = { symbol: source.symbol, at: "2026-11-13T11:00" } as Fill;
    const grouped = fillGroups([base, { ...base, seq: 2 }, { ...base, symbol: other.symbol }], source.symbol);
    expect(grouped.get("2026-11-13")).toHaveLength(2);
  });
  it("separates labels without replacing the true price coordinates", () => {
    const rows = [-12, 2, 3, 137, 140].map((y, i) => ({ y, id: String(i) }));
    const ys = Object.values(spreadLabels(rows, 130));
    expect(ys[0]).toBeGreaterThanOrEqual(11);
    expect(ys.at(-1)).toBeLessThanOrEqual(119);
    ys.slice(1).forEach((y, i) => expect(y - ys[i]).toBeGreaterThanOrEqual(23));
    expect(rows[0].y).toBe(-12);
  });
});

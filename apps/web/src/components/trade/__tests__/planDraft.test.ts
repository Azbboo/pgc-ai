import { describe, expect, it } from "vitest";
import type { ApiPreparationItem } from "@pgc-ai/api-contract";
import { priceScale } from "../CloseComparison";
import { personalBrief } from "@/components/workstation/dayBrief";
import { changesBetween, fromPreparation, fromReport, matchPlans } from "../planDraft";
import type { Plan, Journal } from "../journal";
import { planError, type Terms } from "../planModel";

const symbol = "600410.SH",
  target = "2026-12-14";
const terms: Terms = {
  symbol,
  goal: "核实",
  invalidation: "失效",
  primary: 0,
  scenarios: [{ label: "观察", stop: 8, conditions: ["原条件"], response: "持续观察" }],
};
const original = {
  symbol,
  id: "book:key",
  name: "样本",
  version: "v",
  source: "首选",
  status: "收盘不高于防守价",
  book: { terms, revision: 3 },
  quote: { day: "2026-12-11", price: 7 },
} as Plan;
const item: ApiPreparationItem = {
  symbol,
  name: "样本",
  receipt: "receipt",
  close: 7,
  change_pct: null,
  category: "risk",
  omitted: 0,
  missing: false,
  question: "有何偏差？",
  links: [{ id: "book:key", revision: 3, version: "v", prepared: false }],
  facts: [{ day: "2026-12-11", kind: "risk", ref: "r1", text: "依据未核实", risk: true }],
};

describe("尾盘草稿和次日准备", () => {
  it("沿用原响应与价位，变化只读且不添加重复条件", () => {
    const draft = fromPreparation(item, target, original);
    expect(planError(draft)).toBe("");
    expect(changesBetween(terms, draft)).toEqual([
      {
        label: "情景 1 · 核验条件",
        before: "原条件",
        after: "原条件\n2026-12-14 核对 · 有何偏差？",
      },
    ]);
    const amended = { ...original, book: { ...original.book!, terms: draft } };
    expect(fromPreparation(item, target, amended)).toEqual(draft);
    expect(terms.scenarios[0].conditions).toHaveLength(1);
    const full = {
      ...terms,
      scenarios: [{ ...terms.scenarios[0], conditions: ["1", "2", "3", "4", "5", "6"] }],
    };
    expect(fromPreparation(item, target, { ...original, book: { ...original.book!, terms: full } })).toEqual(
      full
    );
  });
  it("多份预案按原确认记录匹配，核验写入后旧版本不再匹配", () => {
    expect(matchPlans(item, [original])).toEqual([original]);
    expect(matchPlans(item, [{ ...original, book: { ...original.book!, revision: 4 } }])).toEqual([
      undefined,
    ]);
    expect(matchPlans(item, [{ ...original, symbol: "600411.SH" }])).toEqual([undefined]);
    expect(matchPlans(item, [{ ...original, version: "next" }])).toEqual([undefined]);
  });
  it("缺少价位时不画标尺，相同的价格在中间重合", () => {
    expect(priceScale(10)).toBeUndefined();
    expect(priceScale(10, { ...original, stop: 10 })?.left(10)).toBe(50);
    expect(priceScale(10, { ...original, stop: 8, target: 12 })?.left(10)).toBe(50);
    expect(priceScale(10, { ...original, stop: 8, target: 12 })?.left(8)).toBe(2);
  });
  it("新计划引述证据，不虚构价位", () => {
    const draft = fromPreparation({ ...item, links: [] }, target);
    expect(planError(draft)).toBe("");
    expect(draft.goal).toContain("2026-12-11 依据未核实");
    expect(draft.scenarios[0].stop).toBeUndefined();
    const diff = changesBetween(terms, { ...terms, scenarios: [{ ...terms.scenarios[0], stop: null }] });
    expect(diff).toEqual([{ label: "情景 1 · 防守价", before: "8", after: "" }]);
  });
  it("研究建议保留原价位，可追到反证和缺失材料，不串股", () => {
    const source = {
      key: "report",
      revision: 3,
      symbol,
      question: "观察需求",
      kind: "model",
      day: null,
      delivered: "2026-12-11",
      conclusion: "核对订单",
      caution: "成本增加",
      gap: "缺少公告",
    } as const;
    const draft = fromReport(terms, source);
    expect(draft.goal).toContain("核对订单");
    expect(draft.scenarios[0]).toMatchObject({
      stop: 8,
      response: "持续观察",
      conditions: ["原条件", "复查反证 · 成本增加", "核实缺口 · 缺少公告"],
    });
    expect(fromReport(terms, { ...source, symbol: "600411.SH" })).toBe(terms);
    expect(fromReport({ ...terms, goal: "满".repeat(500) }, source).goal).toHaveLength(500);
    expect(fromReport(draft, source)).toEqual(draft);
    expect(planError(draft)).toBe("");
  });
  it("简报标明收盘依据，可定位并优先核对风险", () => {
    const base = {
      ...original,
      book: undefined,
      quote: null,
      id: "slot:1",
      saved_at: "2026-12-10T16:05:00Z",
      status: "观察中",
    };
    const list = personalBrief(undefined, [base, original], []);
    expect(list[0]).toMatchObject({
      date: "2026-12-11",
      link: "/trade?tab=plans&focusPlan=book%3Akey",
      priority: 0,
    });
    expect(list[1].date).toEqual("2026-12-11");
  });
  it("同股不同组合分开结束持仓周期，风险对应正确组合", () => {
    const row = { symbol, book_id: "other", at: "2026-11-19", side: "buy", quantity: 10 };
    const fills = [
      { ...row, seq: 1, thesis: "invalid" },
      { ...row, seq: 2, book_id: "main" },
    ];
    const journal = { account: "actual", positions: [{ symbol }], fills } as Journal;
    expect(personalBrief(journal, [], [])[0].link).toBe("/trade?tab=risk&book=other&focusStock=600410.SH");
    journal.fills.push({ ...journal.fills[0], seq: 3, side: "sell", thesis: "" });
    expect(personalBrief(journal, [], [])[0].text).not.toContain("失效");
  });
});

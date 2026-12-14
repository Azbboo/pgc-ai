import { describe, expect, it } from "vitest";
import { reportChanges } from "./ReportChanges";
import type { Report } from "./model";
import type { ResearchEvent } from "@/lib/researchNotesApi";

const code = "600410.SH";
const removed = "600411.SH";

function sample(revision: number) {
  return {
    revision,
    scope: { symbols: [code], question: "量价如何" },
    evidence: {
      day: "2026-11-30",
      event_count: 0,
      events: [],
      issues: [],
      quotes: [{ symbol: code, name: "样本", observed: 12, sessions: 20, close: 13, pct: 0 }],
    },
    analysis: { summary: "等待验证", counter: [], gaps: [] },
  } as unknown as Report;
}

describe("报告版本对照", () => {
  it("按版号比较相同对象，缺价不当零，区分收录和移出", () => {
    const prior = sample(2),
      next = sample(5);
    prior.scope.symbols.push(removed);
    next.evidence.day = "2026-12-01";
    next.evidence.quotes[0].close = undefined;
    next.analysis.counter = ["缩量"];
    next.analysis.summary = "等待下一次验证";
    const event = { id: "a", symbol: code, title: "更正" } as ResearchEvent;
    prior.evidence.events = [{ ...event, id: "b", title: "变更" }];
    next.evidence.events = [event];
    prior.evidence.event_count = 1;
    next.evidence.event_count = 42;
    expect(reportChanges(next, prior)).toEqual(reportChanges(prior, next));
    const { lines, tags } = reportChanges(next, prior);
    expect(lines).toEqual([
      "样本　13.00 元（0.00%） → 缺价",
      "移除 600411",
      "第 5 版收录　600410　更正",
      "第 2 版收录　600410　变更",
    ]);
    expect(tags).toEqual(expect.arrayContaining(["仅比较留存的公开资料", "结论文字有更新", "反证有更新"]));
  });
  it("缺失来源时不把未检索视为没有新消息", () => {
    const previous = sample(1),
      latest = sample(2);
    expect(reportChanges(previous, latest).tags).toEqual([]);
    previous.evidence.issues = ["events"];
    latest.evidence.events = [{ id: "a" } as ResearchEvent];
    expect(reportChanges(previous, latest).tags).toEqual(["公开资料未能完整核对"]);
    expect(reportChanges(previous, latest).lines).toHaveLength(0);
  });
});

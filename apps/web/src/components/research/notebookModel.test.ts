import { describe, expect, it } from "vitest";
import { receiptFor } from "@/hooks/useTrackingAlerts";
import type { ResearchNote } from "@/lib/researchNotesApi";
import {
  challengeBackground,
  beforeDecision,
  trackingHref,
  checkTime,
  draftKey,
  filterNotes,
  followUp,
} from "./notebookModel";
import { findNotes } from "./ArchiveText";
import { parseHandles } from "./Sharing";

const note: ResearchNote = {
  id: "one",
  symbol: "600410.SH",
  title: "核验走势",
  thesis: "行业出现变化",
  evidence: "初始依据",
  counter: "成交回落",
  deadline: null,
  created_at: "2026-12-03T23:10:00Z",
  shared: null,
  horizon: "trend",
  tracking: { active: true, status: "updated", evidence: "最近依据", as_of: "2026-12-04" },
};

describe("私人研究档案", () => {
  it("指定分享只接受明确且不重复的成员用户名", () => {
    expect(parseHandles("Alpha，beta、Gamma\nmember_4")).toEqual(["alpha", "beta", "gamma", "member_4"]);
    expect(parseHandles("Alpha,ALPHA")).toBeNull();
    expect(parseHandles("user@example.invalid")).toBeNull();
    expect(parseHandles(" ")).toBeNull();
    expect(parseHandles(Array.from({ length: 21 }, (_, index) => "member" + index).join(","))).toBeNull();
  });

  it("不同周期不复用草稿，兼容旧档案与回放手记", () => {
    const keys = new Set([
      draftKey(note.symbol, "short"),
      draftKey(note.symbol, "trend"),
      draftKey(note.symbol, "general"),
    ]);
    expect(keys.size).toBe(3);
    expect(keys.has(note.symbol)).toBe(true);
    const old = { ...note, id: "old", horizon: undefined };
    expect(filterNotes([note, old], false, "general", null)).toEqual([old]);
    expect(filterNotes([note, old], false, "trend", "000001.SZ")).toEqual([]);
  });

  it("先展示到期与缺行情、再展示在跟，已停止的任务保留在后面", () => {
    const rows: ResearchNote[] = [
      { ...note, id: "stopped", tracking: { ...note.tracking!, active: false, status: "stopped" } },
      note,
      {
        ...note,
        id: "pending",
        last_attempt: { checked_at: "2026-12-03T23:10:00Z", as_of: null, issue: "no_snapshot" },
      },
      { ...note, id: "off", tracking: null },
      { ...note, id: "due", tracking: { ...note.tracking!, status: "due" } },
    ];
    expect(filterNotes(rows, true, "all", null).map((n) => n.id)).toEqual([
      "due",
      "pending",
      "one",
      "stopped",
    ]);
    expect(rows[0].id).toBe("stopped");
  });

  it("已读回执只含本次核验编号、版本和日期，不回传研究内容", () => {
    const first = { id: "one", status: "updated" as const, count: 2, generation: 3, as_of: "2026-12-04" };
    const item = { ...first, title: "标题", symbol: "示例", evidence: "依据", updated_at: note.created_at };
    const second = { ...item, count: 3 };
    expect(receiptFor([item, second])).toEqual({ observations: [first, { ...first, count: 3 }] });
  });

  it("按所选记录追问时显式保留日期及当时的依据", () => {
    const text = followUp(note, { as_of: "2026-11-24", evidence: "更早的依据" });
    expect(text).toContain("2026-11-24");
    expect(text).toContain("更早的依据");
    expect(text).not.toContain("最近依据");
    expect(followUp(note)).toContain("最近依据");
    expect(
      followUp({ ...note, thesis: "长".repeat(2000), counter: "长".repeat(2000) }).length
    ).toBeLessThanOrEqual(400);
  });

  it("从消息定位到同一标的的指定判断，关闭后可查看全部", () => {
    const same = { ...note, id: "next", title: "核对另一个判断" };
    const rows = [same, note];
    expect(filterNotes(rows, true, "all", note.symbol, "one")).toEqual([note]);
    expect(filterNotes(rows, true, "all", "000001.SZ", "one")).toEqual([]);
    expect(filterNotes(rows, true, "all", note.symbol, "removed")).toEqual([]);
    const url = new URL(trackingHref(note), "http://localhost");
    expect(Object.fromEntries(url.searchParams)).toEqual({
      symbol: note.symbol,
      tab: "tasks",
      note: note.id,
    });
    expect(beforeDecision(note)).toBe(false);
    const after = { ...note, updated_at: "2026-12-04T07:00:01Z" };
    expect(beforeDecision(after)).toBe(true);
    expect(followUp(after)).toContain("历史参照");
  });

  it("将执行时间转换为上海时区，迁移前的空值不虚构时间", () => {
    expect(checkTime("2026-12-03T23:10:00Z")).toBe("2026-12-04 07:10");
    expect(checkTime(null)).toBe("时间未留存");
  });
});

it("长判断仍保留反证、失效条件和各类来源的摘录，并标记节选", () => {
  const quote = "当日未复权";
  const chosen = "选股记录";
  const short = challengeBackground({ ...note, opposing: "同业减产" }, chosen, quote);
  expect(short.clipped).toBe(false);
  expect(short.excerpt).toContain("已知反证　同业减产");
  const long = challengeBackground(
    {
      ...note,
      thesis: "判断" + "📈".repeat(998),
      opposing: "减产" + "文".repeat(1998),
      evidence: "原始材料" + "据".repeat(1996),
      sources: [
        {
          id: "1",
          title: "披露文本",
          source: "公告",
          symbol: note.symbol,
          kind: "消息",
          origin: "public",
          first_seen: note.created_at,
          released_at: null,
          day: null,
          url: null,
        },
      ],
    },
    chosen,
    quote
  );
  expect(long.clipped).toBe(true);
  expect(long.excerpt.length).toBeLessThanOrEqual(2000);
  expect(decodeURIComponent(encodeURIComponent(long.excerpt))).toBe(long.excerpt);
  for (const part of ["判断📈", "减产文", "原始材料据", "公告 · 披露文本", note.counter, chosen, quote]) {
    expect(long.excerpt).toContain(part);
  }
});

it("档案可用当前简称、代码、判断和来源组合搜索，状态独立筛选", () => {
  const enriched = {
    ...note,
    current_name: "云中数据",
    opposing: "出货量下滑",
    sources: [
      {
        id: "s",
        title: "成立合资公司",
        source: "原始披露",
        symbol: note.symbol,
        kind: "公告",
        origin: "public" as const,
        first_seen: note.created_at,
        released_at: null,
        day: null,
        url: null,
      },
    ],
  };
  const all = [note, enriched];
  expect(findNotes(all, { term: " 云中 600410.sh 下滑  合资 ", state: "new" })).toEqual([enriched]);
  expect(findNotes(all, { term: "出货量", state: "weaker" })).toEqual([]);
  expect(findNotes(all, { term: "", state: "all" })).toBe(all);
});

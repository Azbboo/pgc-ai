import { describe, expect, it } from "vitest";
import type { Fill, Journal } from "../journal";
import { growthProfile, planTiming } from "../growthProfile";

function fill(seq: number, at: string, side: Fill["side"], fields: Partial<Fill> = {}): Fill {
  return {
    at,
    seq,
    side,
    name: "记录",
    symbol: "600410.SH",
    quantity: 100,
    price: 10,
    realized: side === "sell" ? 100 : null,
    fee: 0,
    plan: "",
    reason: "",
    note: "",
    lesson: "",
    mistake: "",
    discipline: "planned",
    ...fields,
  };
}
function book(...fills: Fill[]): Journal {
  return {
    account: "actual",
    revision: 0,
    plans: [],
    daily: {},
    positions: [],
    as_of: null,
    cost: 0,
    realized: 0,
    unrealized: null,
    fees_missing: 0,
    fills,
  };
}
const buy = fill(1, "2026-04-06T09:38", "buy", {
  plan: "slot:0",
  plan_version: "abcd",
  plan_snapshot: {
    id: "slot:0",
    symbol: "600410.SH",
    goal: "目标",
    source: "核心计划 1",
    version: "abcd",
    saved_at: "2026-04-06T01:37:00Z",
    recorded_at: "2026-05-01T05:55:00Z",
  },
});
const sold = fill(2, "2026-05-08T13:41", "sell");

describe("个人能力画像", () => {
  it("后续核验与调整入口不改变确认时间，仅有入池时间不证明事前定价", () => {
    const snap = buy.plan_snapshot!;
    const meta = {
      action: "connect",
      version: "abcd",
      recorded_at: "2026-05-01T00:00:00Z",
    } as import("../planModel").PlanRecord;
    const record = { ...buy, plan: "book:1", plan_snapshot: { ...snap, id: "book:1", book: meta } };
    expect(planTiming(record)).toBe("unverified");
    expect(
      planTiming({
        ...record,
        plan_snapshot: { ...record.plan_snapshot, book: { ...meta, terms_at: snap.saved_at! } },
      })
    ).toBe("prior");
    expect(planTiming({ ...buy, plan: "pool:a", plan_snapshot: { ...snap, id: "pool:a" } })).toBe(
      "unverified"
    );
  });
  it("只统计完整轮次，按平仓日跨月归集，已撤销的操作由账本移除", () => {
    const history = book(buy, sold, fill(3, "2026-05-08T13:55", "buy"));
    const r = growthProfile(history, "duration", 90, "2026-07-20")!;
    expect(r.rounds).toHaveLength(1);
    expect(r.since).toBe("2026-04-22");
    expect(r.ongoing).toBe(1);
    expect(r.scenes[0].name).toBe("21 天及以上");
    expect(r.rounds[0]).toMatchObject({ days: 32, plan: "核心计划", execution: "followed" });
    expect(growthProfile(history, "plan", 90, "2026-05-07")?.rounds).toEqual([]);
    expect(growthProfile(history, "entry", 90, "2026-08-06")?.rounds).toEqual([]);
  });
  it("本人记录和组合相互隔离，不读取模拟成交", () => {
    expect(growthProfile({ ...book(buy, sold), account: "paper" }, "plan", 0)).toBeNull();
    const data = book(buy, { ...buy, seq: 4, book_id: "extra" }, { ...sold, book_id: "extra" });
    expect(growthProfile(data, "entry", 0, "2026-05-08")?.ongoing).toBe(1);
    expect(growthProfile(data, "entry", 0, "2026-05-08")?.rounds.length).toBe(0);
    expect(growthProfile({ ...data, book_id: "extra" }, "entry", 0, "2026-05-08")?.rounds[0].first.seq).toBe(
      4
    );
  });
  it("核对的是计划版本保存时间，不能用记账时间代替，精度不足和事后关联单列", () => {
    expect(planTiming(buy)).toBe("prior");
    for (const [time, expected] of [
      ["2026-04-06T09:38:42+08:00", "same"],
      ["2026-04-06T01:39Z", "later"],
      ["2026-04-05T09:00:00", "unverified"],
      ["", "unverified"],
    ]) {
      const entry = { ...buy, plan_snapshot: { ...buy.plan_snapshot!, saved_at: time } };
      expect(planTiming(entry)).toBe(expected);
      expect(growthProfile(book(entry, sold), "plan", 0, "2026-05-08")?.counts.unverified).toBe(1);
    }
    expect(planTiming({ ...buy, plan_version: "changed" })).toBe("unverified");
    expect(planTiming({ ...buy, symbol: "600411.SH" })).toBe("unverified");
    expect(planTiming({ ...buy, at: "2026-04-06T09:37:02" })).toBe("prior");
  });
  it("同轮分批盈亏逐笔计算分，偏差和成功标记各计一次，有调整不判成偏离", () => {
    const one = book(
      { ...buy, quantity: 200, thesis: "invalid", review_seq: 12, mistake: "exit", success: true },
      {
        ...sold,
        success: true,
        discipline: "adapted",
        realized: 12.64,
        mistake: "exit",
        thesis: "valid",
        review_seq: 8,
      },
      { ...sold, seq: 3, realized: -12.64, at: "2026-05-08T14:59" }
    );
    const result = growthProfile(one, "plan", 365, "2026-12-04")!;
    expect(result.rounds[0]).toMatchObject({ net: 0, thesis: "invalid", execution: "adapted" });
    expect(result.marked).toHaveLength(1);
    expect(result.success).toHaveLength(1);
    expect(result.repeated).toHaveLength(0);
    expect(result.recurring).toHaveLength(0);
    expect(result.zero).toHaveLength(1);
  });
  it("允许盈利和偏差并存，未知费用不参与盈亏，按月对照不重复计数", () => {
    const result = growthProfile(
      book(
        { ...buy, success: true, mistake: "size" },
        { ...sold, discipline: "unplanned" },
        { ...buy, seq: 3, at: "2026-06-02T09:31", fee: null, mistake: "size" },
        { ...sold, seq: 4, at: "2026-06-05T10:30", success: true, discipline: "" }
      ),
      "entry",
      0,
      "2026-06-05"
    )!;
    expect(result.repeated[0]).toMatchObject({ key: "size" });
    expect(result.repeated[0].rounds).toHaveLength(2);
    expect(result.recurring[0].success).toHaveLength(2);
    expect(result.months.map((m) => m.name)).toEqual(["2026-06", "2026-05"]);
    expect(result.unknown).toHaveLength(1);
    expect(result.counts.partial).toBe(1);
    expect(result.wins[0].execution).toBe("unplanned");
    expect(result.losses).toHaveLength(0);
  });
  it("缺失的卖出盈亏不计为持平", () => {
    const r = growthProfile(book(buy, { ...sold, realized: null }), "plan", 90, "2026-05-09")!;
    expect(r.unknown).toHaveLength(1);
    expect(r.zero).toHaveLength(0);
  });
  it("仅展示至少十轮完整评价的执行样本，不拿盈亏筛选场景", () => {
    const rows: Fill[] = [];
    for (let i = 0; i < 11; i++) {
      const date = "2026-06-" + String(10 + i).padStart(2, "0");
      rows.push(
        { ...buy, seq: i * 2 + 1, at: date + "T09:40" },
        {
          ...sold,
          seq: i * 2 + 2,
          at: date + "T14:52",
          realized: -5,
          discipline: i === 0 ? "" : i === 1 ? "unplanned" : "planned",
        }
      );
    }
    const profile = growthProfile(book(...rows), "plan", 0, "2026-07-01")!;
    expect(profile.losses).toHaveLength(11);
    expect(profile.supported[0].judged).toBe(10);
    expect(profile.supported[0].rounds).toHaveLength(9);
    expect(profile.recurring).toHaveLength(0);
    expect(growthProfile(book(...rows.slice(0, -2)), "plan", 0, "2026-07-01")?.supported).toEqual([]);
  });
});

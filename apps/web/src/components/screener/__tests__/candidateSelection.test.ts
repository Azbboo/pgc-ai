import { describe, expect, it } from "vitest";
import type { StrategyArenaPickItem } from "@/types/terminal";
import { selectCandidates } from "../candidateSelection";

const stage = { blocked: false, demoted: false, preferredStage: false, stageLabel: "分歧" };

function row(id: number, overrides: Partial<StrategyArenaPickItem> = {}): StrategyArenaPickItem {
  return {
    symbol: `test-${id}`,
    code: String(id),
    name: "样本",
    industry: `行业${id}`,
    price: 10,
    pct_chg: 2,
    amount_yi: 9,
    score: 90 - id,
    grade: "A",
    rank_idx: id,
    emotion_stage: "diverge",
    emotion_temp: 50,
    sector_zt_count: 2,
    signal_tag: "",
    reason_brief: "",
    quadrant: { x: 0, y: 0, size: 1, sweet: false },
    levels: { strike_low: 0, strike_high: 0, stop_price: 0, target_price: 0, rr_ratio: 0, ma5: 9, ma10: 8 },
    factors: { main_net_yi: 3, vol_mult: 1.5 },
    ...overrides,
  };
}

describe("候选精选", () => {
  it("合并同组价量、同源净额与重复策略，同一只股票只计一次", () => {
    const badge = {
      strategy_id: "first_board",
      name: "首板",
      short_name: "首板",
      grade: "A",
      score: 78,
      signal_tag: "",
    } as const;
    const stock = row(1, {
      factors: { vol_mult: 2, main_net_yi: 2, net_yi: 3, mf_net_yi: 2 },
      matched_strategies: [badge, badge, { ...badge, strategy_id: "vol_breakout" }],
    });
    const data = selectCandidates([stock, stock], stage);
    expect(data.all).toHaveLength(1);
    expect(data.evaluations.get(stock.symbol)).toMatchObject({ hits: 2, count: 3, level: "core" });
  });

  it("即使命中五套，单靠涨幅、量比和环境仍然允许零精选", () => {
    const stock = row(1, { hit_strategy_count: 5, sector_zt_count: 0, factors: { vol_mult: 8 } });
    const data = selectCandidates([stock], { ...stage, preferredStage: true });
    expect(data.all).toEqual([stock]);
    expect(data.focus).toHaveLength(0);
    expect(data.core).toHaveLength(0);
    expect(data.evaluations.get(stock.symbol)).toMatchObject({
      hits: 5,
      count: 2,
      reason: "缺资金或板块支持",
    });
  });

  it("两组证据可进重点，核心要求至少三组，缺失资金要说明", () => {
    const stock = row(1, { factors: {} });
    const data = selectCandidates([stock], stage);
    expect(data.focus).toEqual([stock]);
    expect(data.core).toHaveLength(0);
    expect(data.evaluations.get(stock.symbol)?.groups).toContainEqual({
      name: "资金",
      supports: false,
      detail: "缺个股资金净额",
    });
    expect(selectCandidates([stock], { ...stage, preferredStage: true }).core).toEqual([stock]);
  });

  it("有限价格、风险、基本面、板块补充与观察期均按实际状态处理", () => {
    const raw = [
      row(1, { price: Number.NaN }),
      row(2, { amount_yi: 0 }),
      row(3, { unified_grade: "AVOID" }),
      row(4, { fundamental_warnings: ["待核验"] }),
      row(5, { factors: { is_sector_member: true, main_net_yi: 8 } }),
      row(6, { factors: { break_risk: "高" } }),
    ];
    const data = selectCandidates(raw, stage);
    expect(data.all).toEqual(raw);
    expect(data.focus).toHaveLength(0);
    expect(data.evaluations.get("test-5")?.hits).toBe(0);
    expect(selectCandidates([row(7)], { ...stage, blocked: true }).focus).toHaveLength(0);
    expect(selectCandidates([row(7)], { ...stage, demoted: true }).focus).toHaveLength(0);
    expect(selectCandidates([], stage).core).toHaveLength(0);
  });

  it("固定精选上限及同行业分散上限，不修改原始数据，排序不影响成员", () => {
    const raw = Array.from({ length: 25 }, (_, id) => row(id));
    const data = selectCandidates(raw, stage);
    expect(data.focus).toHaveLength(20);
    expect(data.core).toHaveLength(5);
    expect(data.all).toHaveLength(25);
    expect(selectCandidates([...raw].reverse(), stage).core).toEqual(data.core);
    const single = selectCandidates(
      raw.map((item) => ({ ...item, industry: "同一行业" })),
      stage
    );
    expect(single.focus).toHaveLength(4);
    expect(single.core).toHaveLength(2);
    expect(single.evaluations.get("test-4")?.reason).toBe("同行业重点已满");
  });
});

describe("分级保护与可撤回的偏好", () => {
  it("排序降权保留原始分，暂停只拦核心，缺依据不入选", () => {
    const reduced = row(0, { selection_guard: { level: "reduce", weight: 0.75, reason: "观察走弱" } });
    const paused = row(1, { selection_guard: { level: "pause", weight: 0.5, reason: "暂停核心" } });
    const regular = row(9);
    const data = selectCandidates(
      [
        reduced,
        paused,
        regular,
        row(10, { risk_unverified: true }),
        row(11, { selection_blocked: true }),
        row(12, { insufficient_history: true }),
      ],
      stage
    );
    expect(data.focus).toEqual([regular, reduced, paused]);
    expect(data.core).toEqual([regular, reduced]);
    expect(data.all).toHaveLength(6);
    expect(reduced.score).toBe(90);
    expect(data.evaluations.get(paused.symbol)?.reason).toMatch(/暂停/);
    expect(data.evaluations.get(reduced.symbol)?.adjustment).toBe("观察走弱");
  });
  it("只对已入选者按偏好穿插探索，关闭还原公共顺序", () => {
    const rows = Array.from({ length: 24 }, (_, i) => row(i));
    const base = selectCandidates(rows, stage);
    const ranked = selectCandidates(rows, {
      ...stage,
      interests: new Set(["行业4", "行业5", "行业6", "行业7", "行业21"]),
    });
    expect(ranked.focus.slice(0, 5)).toEqual([rows[4], rows[0], rows[5], rows[6], rows[1]]);
    expect(ranked.focus).not.toContain(rows[21]);
    expect(ranked.all).toEqual(base.all);
    expect(ranked.core).toHaveLength(5);
    expect(ranked.evaluations.get("test-0")?.preference).toBe("保留探索");
    expect(selectCandidates(rows, stage)).toEqual(base);
  });
});

it("异常净额不回退到其他正值，保护原因随原始信号保留", () => {
  const suspect = row(1, { sector_zt_count: 0, factors: { main_net_yi: 95, net_yi: 2 } });
  const blocked = row(2, { selection_blocked: true, protection: "全市场炸板率待核" });
  const result = selectCandidates([suspect, blocked], stage);
  expect(result.all).toHaveLength(2);
  expect(result.focus).toHaveLength(0);
  expect(result.evaluations.get(suspect.symbol)?.groups[1]).toMatchObject({
    supports: false,
    detail: "资金与成交额不符，待核",
  });
  expect(result.evaluations.get(blocked.symbol)?.reason).toBe("全市场炸板率待核");
});

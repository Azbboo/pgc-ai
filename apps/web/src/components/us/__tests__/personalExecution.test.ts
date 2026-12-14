import { describe, it, expect } from "vitest";
import {
  bookResult,
  postedResult,
  type Journal,
  rowsFromForm,
  viewGroups,
  scopeAttribution,
  type Group,
} from "../personalExecution";
import { readStressFile, stressStamp } from "../stressFile";
import { exposureBySymbol, initialBook, type Exposure } from "../../trade/capital";

describe("账本范围与归因", () => {
  it("区分没有平仓与平价退出", () => {
    const open = { legs: [{ exits: [] }], realized: 0 } as unknown as Group;
    const even = { legs: [{ exits: [{ pnl: { net: 0 } }] }], realized: 0 } as unknown as Group;
    expect(postedResult(open)).toBeNull();
    expect(bookResult({ groups: [open], realized: 0 } as Journal)).toBeNull();
    expect(postedResult(even)).toBe(0);
    expect(scopeAttribution(even)).toMatchObject({ stock: 0, options: null });
    const split = {
      legs: [{ occ: "合约", exits: [0.1, 0.2, -0.3].map((net) => ({ pnl: { net } })) }],
    } as Group;
    expect(scopeAttribution(split)).toMatchObject({ options: 0, stock: null });
    expect(bookResult({ groups: [open, even], realized: 0 } as Journal)).toBe(0);
  });
  it("新增行按独立编号收集字段，正股忽略合约乘数", () => {
    const f = new FormData();
    for (const [key, value] of Object.entries({
      symbol: "nvda",
      strategy: "组合",
      price0: "0.4",
      fee0: "0",
      multiplier0: "20",
      quantity0: "0.003",
      side0: "long",
      occ3: "o:nvda260102c00120000",
      price3: "1",
      quantity3: "2",
      side3: "short",
      multiplier3: "100",
      fee3: "0.9",
    }))
      f.set(key, value);
    const event = rowsFromForm(
      { kind: "open", symbol: "" },
      [
        { key: 0, option: false },
        { key: 3, option: true },
      ],
      f
    );
    expect(event).toMatchObject({
      symbol: "NVDA",
      legs: [
        { multiplier: 1, quantity: "0.003" },
        { multiplier: 100, occ: "O:NVDA260102C00120000" },
      ],
    });
  });
  it("未选择腿不提交，退出日期也可筛选，事件判断不重复入账", () => {
    const group = {
      symbol: "NVDA",
      strategy: "组合",
      at: "2024-01-10T11:00",
      group: 1,
      state: "settlement",
      legs: [
        { leg: 1, occ: "", remaining: 1, exits: [{ at: "2024-01-19T15:40", pnl: { net: -5 } }] },
        {
          leg: 2,
          occ: "NVDA240119C00115000",
          remaining: 1,
          exits: [{ at: "2024-01-12T09:59", pnl: { net: 150, gap: "缺价" } }],
        },
      ],
    } as Group;
    const f = new FormData();
    const d = { kind: "close", group } as const;
    expect(() => rowsFromForm(d, [], f)).toThrow();
    f.set("pick1", "on");
    f.set("quantity1", "1");
    expect(rowsFromForm(d, [], f)).toMatchObject({ legs: [{ leg: 1, quantity: "1", outcome: "trade" }] });
    expect(viewGroups([group], "nvda", "settlement", "2024-01-12")).toHaveLength(1);
    expect(scopeAttribution(group)).toMatchObject({ stock: -5, options: 150, gaps: 1 });
  });
  it("同标的汇总各腿绝对成本", () => {
    expect(initialBook("../")).toBe("main");
    const rows = [
      { symbol: "A", cost: 12 },
      { symbol: "B", cost: 22 },
      { symbol: "A", cost: 16 },
    ] as Exposure[];
    expect(exposureBySymbol(rows)[0]).toMatchObject({ symbol: "A", share: 56, cost: 28 });
    expect(exposureBySymbol([{ ...rows[0], cost: 0 }])[0].share).toBeNull();
  });
});

describe("复算文件", () => {
  const src = {
    version: "v1",
    underlying: "NVDA",
    valuation_date: "2026-12-01",
    spot: 145,
    snapshot_id: "test",
    source_label: "报价",
    fee_per_contract: 0,
    slippage_per_share: 0,
    rate_pct: 4,
    candidates: [
      {
        name: "组合",
        legs: [
          {
            occ_symbol: "NVDA261218C00145000",
            side: "BUY",
            iv: 0.5,
            entry_price: 2,
            contracts: 1,
            basis: "chain",
          },
        ],
      },
    ],
    shocks: [{ name: "基准", move_pct: 0, iv_points: 0, days: 0 }],
  };
  const read = (overrides: object) => readStressFile(stressStamp + JSON.stringify({ ...src, ...overrides }));
  it("不沿用文件报价的来源声明", () => {
    expect(read({})).toMatchObject({
      source_label: "文件复算 · 输入假设",
      snapshot_id: "",
      candidates: [{ legs: [{ basis: "assumed" }] }],
    });
  });
  it("未知字段、空方案、无效日期和跨标的混入均拒绝", () => {
    for (const value of [
      { extra: "test" },
      { underlying: "SPY" },
      { valuation_date: "2026-02-31" },
      { valuation_date: "2026-12-19" },
      { candidates: [] },
      { spot: null },
    ])
      expect(() => read(value)).toThrow();
  });
});

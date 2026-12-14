import { describe, expect, it } from "vitest";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { activeMainline } from "@/stores/mainline";
import type { SectorResonanceItem as Sector } from "@/lib/sectorResonanceApi";
import type { Journal } from "@/components/trade/journal";
import {
  exposure,
  follow,
  lineQuote,
  lineResearch,
  mainlineQuestion,
  selectLead,
  stableSectors,
} from "../mainlineModel";

const a = "600410.SH",
  b = "600519.SH",
  day = "2026-12-04";
const sector = {
  level: "INDUSTRY",
  sector_code: "IND:软件",
  sector_name: "软件",
  trade_date: day,
  member_count: 8,
  member_total: 10,
  avg_pct: 0.8,
  red_ratio_pct: 75,
  phase: "轮动",
  core_leaders: [
    { name: "样本", symbol: a, price: 10, pct_chg: 2 },
    { name: "乙", symbol: b, price: 30, pct_chg: 1 },
  ],
} as Sector;

describe("主线联动", () => {
  it("自动刷新保留原位置，新入榜的补空位，收窄时不保留旧数据", () => {
    const ranked = (codes: string[]) => codes.map((sector_code) => ({ ...sector, sector_code, avg_pct: 3 }));
    const codes = (q: string[]) => stableSectors(ranked(q), ["A", "B", "C"]).map((r) => r.sector_code);
    expect(codes(["C", "A", "B"])).toEqual(["A", "B", "C"]);
    expect(codes(["D", "C", "A", "E"])).toEqual(["A", "D", "C", "E"]);
    expect(codes(["C", "A"])).toEqual(["A", "C"]);
    expect(codes([])).toEqual([]);
    expect(stableSectors(ranked(["C", "B", "A"]), [])[0].sector_code).toBe("C");
  });
  it("先保留板块里的当前核心，找不到时选择有对应日行情的领先股", () => {
    expect(selectLead(sector, [a, b], b)?.symbol).toBe(b);
    expect(selectLead(sector, [a, b], "other")?.symbol).toBe(a);
    expect(selectLead(sector, [b], a)?.symbol).toBe(b);
    expect(selectLead(sector, [], a)).toBeNull();
    expect(selectLead({ ...sector, core_leaders: [] }, [a], a)).toBeNull();
  });
  it("完整成员求交、清仓退出核对，模拟账本和缺失数据不推断为零", () => {
    const journal = {
      account: "actual",
      positions: [{ symbol: b, cost: 200 }],
      plans: [{ symbol: b }, { symbol: a }],
      cost: 500,
      fills: [
        { symbol: b, side: "buy", quantity: 3 },
        { symbol: b, side: "sell", quantity: 3 },
        { symbol: b, book_id: "other", side: "buy", quantity: 8 },
      ],
    } as Journal;
    const match = exposure([b], journal)!;
    expect(match.costPct).toBe(40);
    expect(match.plans).toEqual([{ symbol: b }]);
    expect(match.books.get(b)).toEqual(["other"]);
    const opening = {
      ...journal,
      fills: [],
      positions: journal.positions.map((p) => ({ ...p, book_ids: ["extra"] })),
    };
    expect(exposure([b], opening)?.books.get(b)).toEqual(["extra"]);
    expect(exposure(undefined, journal)).toBeUndefined();
    expect(exposure([b], { ...journal, account: "paper" })).toBeUndefined();
    expect(exposure([], { ...journal, cost: 0 })?.costPct).toBeNull();
  });
  it("只叠加同一交易日的同股盘中记录", () => {
    const stock = sector.core_leaders![0];
    const tick = { symbol: a, trade_date: day, vwap: 11, price: 11, pct_chg: 3 };
    expect(lineQuote(stock, day, day, tick).price).toBe(11);
    for (const patch of [
      { price: 0 },
      { is_snapshot: true },
      { symbol: b },
      { trade_date: undefined },
      { pct_chg: Infinity },
    ]) {
      expect(lineQuote(stock, day, day, { ...tick, ...patch }).price).toBe(10);
    }
    expect(lineQuote(stock, day, "2026-12-05", tick).price).toBe(10);
  });
  it("只传递日期和公开板块依据，保留已有锁定对象和未发出的问题", () => {
    const saved = useTerminalStore.getState();
    try {
      const f = follow(sector, sector.core_leaders![0]);
      useTerminalStore.setState({ lockedCopilotSymbol: b, pendingAgentQuestion: "保留", chartPlan: "old" });
      saved.focusMainline(f, "list");
      const s = useTerminalStore.getState();
      expect(s).toMatchObject({
        leftTab: "mainline",
        activeSymbol: a,
        chartPlan: null,
        lockedCopilotSymbol: b,
        pendingAgentQuestion: "保留",
      });
      expect(activeMainline(s)).toEqual(f);
      expect(activeMainline({ ...s, hideSymbols: true })).toBeNull();
      expect(activeMainline({ ...s, activeSymbol: b })).toBeNull();
      const question = mainlineQuestion(f);
      expect(question).toContain(day);
      expect(question).not.toContain("持仓");
      expect(new URL(lineResearch(f), "https://example.com").searchParams.get("sector")).toBe("IND:软件");
      s.selectStock(b, false);
      expect(useTerminalStore.getState().mainline).toBeNull();
    } finally {
      useTerminalStore.setState(saved);
    }
  });
});

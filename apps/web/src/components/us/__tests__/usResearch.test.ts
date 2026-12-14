import { describe, expect, it } from "vitest";
import type { ApiUsFlowEventItem, ApiUsOptionContractItem, ApiUsPositionItem } from "@pgc-ai/api-contract";
import { contractInputs, flowInputs } from "@/lib/usContractInputs";
import { createLabLegFromContract } from "@/lib/usLabLegOps";
import { buildPresetLegs } from "@/lib/usLabHelpers";
import { resolveExpiry } from "../usMarketState";
import { summarizeUsLedger, usLedgerDate } from "../usReview";

describe("报价与模拟隔离", () => {
  it("0DTE 未匹配时不回退到其他到期日", () => {
    const week = { expiration: "2026-12-18", dte: 7, is_weekly: true };
    const today = { expiration: "2026-12-11", dte: 0 };
    expect(resolveExpiry([week], "0DTE", week.expiration)).toBeUndefined();
    expect(resolveExpiry([week, today], "0DTE", week.expiration)).toBe(today.expiration);
    expect(resolveExpiry([week], "MONTHLY", week.expiration)).toBeUndefined();
    expect(resolveExpiry([week], "ALL", null)).toBe(week.expiration);
  });

  it("缺少权利金或波动率不直接载入，手动预设显式标记", () => {
    expect(contractInputs({ ask: 0, iv: 0.25 })).toBeNull();
    expect(contractInputs({ mid: 1.2, iv: null })).toBeNull();
    expect(contractInputs({ mid: Infinity, iv: 0.37 })).toBeNull();
    expect(contractInputs({ mid: 0, ask: 2, last: 1.5, iv: 0, implied_volatility: 28 })).toEqual({ entry_price: 2, iv: 0.28 });
    expect(flowInputs({ last_price: 0, ask: 0, bid: 0, iv: 0.5 } as ApiUsFlowEventItem)).toBeNull();
    expect(createLabLegFromContract({ mid: 1.2 } as ApiUsOptionContractItem, "SPY")).toBeNull();
    expect(buildPresetLegs("STRADDLE", "SPY", 600, "2026-12-18").every((leg) => leg.assumed)).toBe(true);
  });
});

describe("模拟账本复盘", () => {
  it("无时区的账本时间按协调世界时解析，正确处理美东夏令时", () => {
    expect(usLedgerDate("2026-07-12 04:01:00")).toBe("2026-07-12");
    expect(usLedgerDate("2026-12-12 04:01:00")).toBe("2026-12-11");
    expect(usLedgerDate("2026-12-12T00:00:00-05:00")).toBe("2026-12-12");
    expect(usLedgerDate(null)).toBe("");
  });
  it("不将未平仓、缺失记录作为零损益计入分母", () => {
    const rows = [
      { status: "OPEN", unrealized_pnl: 500 },
      { status: "CLOSED", realized_pnl: null },
      { status: "CLOSED", realized_pnl: 100 },
      { status: "CLOSED", realized_pnl: -20 },
    ] as ApiUsPositionItem[];
    expect(summarizeUsLedger(rows)).toEqual({ held: 1, closed: 3, measured: 2, wins: 1, realized: 80, winPct: 50 });
    expect(summarizeUsLedger([]).realized).toBeUndefined();
  });
});

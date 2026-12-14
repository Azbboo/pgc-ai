import { describe, expect, it } from "vitest";
import type { ApiUsOptionContractItem } from "@pgc-ai/api-contract";
import { chainDefaults, chainLayout, nearMoney } from "@/lib/usChainLayout";
import { formatOccSymbol, pairChainRows } from "@/lib/usOptionsHelpers";
import { latestQuote } from "../usMarketState";

describe("两侧行情与显示偏好", () => {
  it("按合约身份对齐，正股价缺失时不标平值", () => {
    const contracts = [-1, 0, 98, 100, 102].map((strike) => ({ strike }) as ApiUsOptionContractItem);
    const rows = pairChainRows(contracts, [], 0);
    expect(rows.map((r) => r.strike)).toEqual([98, 100, 102]);
    expect(rows.every((r) => !r.isAtm && !r.put)).toBe(true);
    expect(formatOccSymbol("NVDA", "2028-03-17", "call", 0)).toBe("");
    expect(formatOccSymbol("NVDA", "2028-03-17", "unknown", 100)).toBe("");
  });
  it("上下档位遇到单边缺口时保持中心", () => {
    const rows = Array.from({ length: 21 }, (_, strike) => ({ strike, isAtm: strike === 2 }));
    expect(nearMoney(rows, "5").map((r) => r.strike)).toEqual([0, 1, 2, 3, 4, 5, 6, 7]);
    expect(nearMoney(rows, "all")).toHaveLength(21);
    expect(
      nearMoney(
        rows.map((r) => ({ ...r, isAtm: false })),
        "5"
      )
    ).toHaveLength(21);
  });
  it("旧版布局填入可用默认值，顺序保留", () => {
    expect(chainLayout({})).toEqual(chainDefaults);
    expect(chainLayout({ usChainMetrics: ["IV", "Ask", "Ask", "Vol"] }).usChainMetrics).toEqual([
      "IV",
      "Ask",
      "Vol",
    ]);
  });
  it("滞后的推送不覆盖更近的查询，来源时间缺失不标实时", () => {
    const now = Date.parse("2026-12-01T14:31:00Z");
    const incoming = {
      symbol: "NVDA",
      price: 92,
      source_mode: "advanced_live",
      is_delayed: false,
      timestamp_et: "2026-12-01T09:30:30-05:00",
    };
    const q = { ...incoming, price: 93, updated_ts_ms: now };
    expect(latestQuote("NVDA", q, incoming, now).price).toBe(q);
    expect(latestQuote("NVDA", incoming, q, now).tick).toBe(q);
    expect(latestQuote("AMD", q, incoming, now).price).toBeNull();
    expect(latestQuote("NVDA", undefined, incoming, now + 100_000).price?.source_mode).toBe("historical");
    expect(latestQuote("NVDA", undefined, incoming, now + 100_000).tick).toBeNull();
    expect(latestQuote("NVDA", { ...incoming, timestamp_et: "" }, undefined, now).price?.source_mode).toBe(
      "unverified"
    );
  });
});

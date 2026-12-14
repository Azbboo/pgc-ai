import { describe, expect, it } from "vitest";
import { streamStatus, marketStatus, matchesCycle, validQuote } from "../usMarketState";

describe("期权工作台的报价与到期筛选", () => {
  it("排除缺失、无效和未开通的标的价格", () => {
    const base = { symbol: "NVDA", price: 100 };
    expect(validQuote(base)).toBe(base);
    expect(validQuote()).toBeNull();
    for (const price of [0, -1, Infinity, NaN]) expect(validQuote({ ...base, price })).toBeNull();
    expect(validQuote({ ...base, source_mode: "unavailable" })).toBeNull();
  });

  it("只有明确的实时数据才显示实时状态", () => {
    expect(marketStatus(null)).toBe("暂无行情");
    expect(marketStatus({ source_mode: "unavailable", is_delayed: false })).toBe("暂无行情");
    expect(marketStatus({ is_delayed: false })).toBe("实时行情");
    expect(marketStatus({ is_delayed: true, delay_minutes: 15 })).toBe("延迟 15 分钟");
  });

  it("支持同日到期与周度标记重叠", () => {
    const date = { expiration: "2026-12-11", dte: 0, is_0dte: true, cycle_type: "WEEKLY" };
    expect(matchesCycle(date, "ALL")).toBe(true);
    expect(matchesCycle(date, "0DTE")).toBe(true);
    expect(matchesCycle(date, "WEEKLY")).toBe(true);
    expect(matchesCycle(date, "MONTHLY")).toBe(false);
  });
});

describe("顶栏推送时效", () => {
  const now = Date.parse("2026-12-01T14:31:00Z");
  const tick = {
    symbol: "NVDA",
    price: 125,
    source_mode: "advanced_live",
    is_delayed: false,
    updated_ts_ms: now,
  };
  const delayed = {
    ...tick,
    symbol: "QQQ",
    source_mode: "starter_delayed",
    is_delayed: true,
    delay_minutes: 15,
    updated_ts_ms: now - 900_000,
  };
  it("心跳、断开、行情过期和时间异常都不能支撑实时状态", () => {
    expect(streamStatus({}, true, now).fresh).toBe(false);
    expect(streamStatus({ NVDA: tick }, false, now).fresh).toBe(false);
    for (const q of [
      { ...tick, price: 0 },
      { ...tick, updated_ts_ms: 0 },
      { ...tick, updated_ts_ms: now + 65_000 },
      { ...tick, source_mode: "snapshot" },
      { ...tick, source_mode: "historical" },
      { ...tick, source_mode: "unavailable" },
    ]) {
      expect(streamStatus({ NVDA: q }, true, now).fresh).toBe(false);
    }
    expect(streamStatus({ NVDA: tick }, true, now + 121_000).label).toBe("推送待更新");
  });
  it("按每个数据源的延迟判断，同屏时效不一致时保留提示", () => {
    expect(streamStatus({ NVDA: tick }, true, now).live).toBe(true);
    expect(streamStatus({ QQQ: delayed }, true, now).label).toBe("延迟 15 分钟");
    expect(streamStatus({ QQQ: delayed, NVDA: tick }, true, now).label).toBe("时效不一");
    expect(streamStatus({ QQQ: delayed }, true, now + 185_000).fresh).toBe(false);
  });
});

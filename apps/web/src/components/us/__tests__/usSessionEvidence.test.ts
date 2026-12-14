import { describe, expect, it } from "vitest";
import type {
  ApiUsFlowEventItem,
  ApiUsOptionChainResponse,
  ApiUsOptionContractItem,
  ApiUsPositionItem,
} from "@pgc-ai/api-contract";
import { labPreset, labReference, legBasis } from "../labReference";
import { pinCandidate } from "../stressPlan";
import { buildPresetLegs } from "@/lib/usLabHelpers";
import {
  availableDates,
  daysToExpiry,
  easternStamp,
  flowBlockedReason,
  flowEvidence,
  matchingChain,
} from "../usSession";
import {
  positionPayload,
  premiumCash,
  settlement,
  strategyGroup,
  validateCombination,
} from "../usLedgerEvidence";

const day = "2026-12-11";
const call: ApiUsOptionContractItem = {
  underlying: "SPY",
  expiration: day,
  occ_symbol: "O:SPY261211C00600000",
  option_type: "call",
  contract_type: "call",
  strike: 600,
  mid: 1.25,
  iv: 0.21,
};
const legs = buildPresetLegs("VERTICAL_SPREAD", "SPY", 600, day).map((l) => ({
  ...l,
  entry_price: 1.25,
  iv: 0.21,
}));
const flow: ApiUsFlowEventItem = {
  ...call,
  last_price: 1.25,
  aggressor: "SNAPSHOT_DELTA",
  flow_tag: "UNUSUAL_VOL",
  dte: 0,
  event_id: "event",
  notional_usd: 125,
  option_symbol: call.occ_symbol,
  side_sentiment: "NEUTRAL",
  size: 1,
  ts: "2026-12-11T15:00:00Z",
  bid: 0,
  ask: 0,
  iv: 0.21,
  volume: 1,
  open_interest: 2,
  vol_gt_oi: false,
  vol_oi_ratio: 0.5,
};

describe("美东到期与合约身份", () => {
  it("按美东日历换日，跨夏令时仍按日计数，不擅自猜测盘中截止时间", () => {
    expect(easternStamp("2026-12-12T04:50:00Z")).toBe("2026-12-11 23:50:00");
    expect(easternStamp("2026-07-12T04:50:00Z")).toBe("2026-07-12 00:50:00");
    expect(easternStamp("2026-07-12 04:50:00")).toBe("");
    expect(daysToExpiry("2026-03-09", "2026-03-07")).toBe(2);
    expect(daysToExpiry("2026-02-30", day)).toBeNull();
    expect(daysToExpiry(day, day)).toBe(0);
  });
  it("已到期或无效日期不会被当作当日到期，刷新旧剩余天数", () => {
    const dates = availableDates(
      [
        { expiration: "2026-12-10", dte: 0 },
        { expiration: "2026-13-31", dte: 0 },
        { expiration: day, dte: 1 },
        { expiration: "2026-12-15", dte: 5 },
      ],
      day
    );
    expect(dates.map((d) => d.dte)).toEqual([0, 4]);
  });
  it("拦截跨标的、跨日期、行权价不匹配以及看涨与看跌串行", () => {
    const chain: ApiUsOptionChainResponse = {
      underlying: "SPY",
      expiration: day,
      spot_price: 600,
      calls: [
        call,
        { ...call, strike: 598 },
        { ...call, underlying: "QQQ" },
        { ...call, expiration: "2026-12-18" },
      ],
      puts: [call],
    };
    expect(matchingChain(chain, "SPY", day)?.contracts).toEqual([call]);
    expect(matchingChain(chain, "QQQ", day)).toBeNull();
    expect(matchingChain(chain, "SPY", "2026-12-19")).toBeNull();
    expect(matchingChain({ ...chain, source_mode: "unavailable" }, "SPY", day)).toBeNull();
  });
  it("异常放量标签仍可能来自快照，过期和缺价不会自动载入沙盘", () => {
    expect(flowEvidence(flow)).toBe("快照估算");
    expect(flowEvidence({ ...flow, aggressor: "SELL_BID" })).toBe("逐笔汇总");
    expect(flowBlockedReason(flow, day)).toBeNull();
    expect(flowBlockedReason(flow, "2026-12-12")).toBe("已到期");
    expect(flowBlockedReason({ ...flow, last_price: 0, bid: 1, ask: 1.5 }, day)).toBe("缺报价");
    expect(flowBlockedReason({ ...flow, observations: "unknown" }, day)).toBe("来源待核");
    expect(flowEvidence({ ...flow, observations: "snapshot", aggressor: "BUY_ASK" })).toBe("快照估算");
    expect(flowBlockedReason({ ...flow, strike: 599 }, day)).toBe("合约待核");
  });
});

describe("模拟记录与复盘证据", () => {
  it("受理当日，拦截过期、入场价异常、超量及标的不一致", () => {
    expect(validateCombination(legs, "SPY", day)).toBeNull();
    expect(validateCombination(legs, "SPY", "2026-12-12")).toContain("已到期");
    expect(validateCombination(legs, "NVDA", day)).toContain("不符");
    for (const price of [0, -1, NaN, Infinity]) {
      expect(validateCombination([{ ...legs[0], entry_price: price }], "SPY", day)).toContain("入场价");
    }
    expect(validateCombination([{ ...legs[0], contracts: 10001 }], "SPY", day)).toContain("张数");
  });
  it("净权利金和已实现损益按买卖方向、张数和乘数计算，零价结算有效", () => {
    const buy = { ...legs[0], contracts: 3, entry_price: 1.5 };
    const sell = { ...buy, side: "SELL" as const };
    expect(premiumCash(buy)).toBe(-450);
    expect(premiumCash(sell)).toBe(450);
    expect(settlement(buy, 2)?.pnl).toBe(150);
    expect(settlement(sell, 2)?.pnl).toBe(-150);
    expect(settlement(buy, 0)?.pnl).toBe(-450);
    expect(settlement(buy, null)).toBeNull();
    expect(settlement(buy, NaN)).toBeNull();
  });
  it("备注逐腿保留假设和依据，无组号的历史记录不会混在一起", () => {
    const group = positionPayload("SPY", "abc", "测试", legs, "复查波动率");
    expect(group.legs[0].review_note).toContain("假设参数");
    expect(group.legs[1].review_note).toContain("复查波动率");
    expect(group.legs.map((x) => x.strategy_group_id)).toEqual(["abc", "abc"]);
    const old = { underlying: "SPY", position_id: "p1", strategy_group_id: "" } as ApiUsPositionItem;
    expect(strategyGroup(old)).not.toBe(strategyGroup({ ...old, position_id: "p2" }));
  });
});

describe("沙盘的报价证据", () => {
  const chain: ApiUsOptionChainResponse = {
    underlying: "SPY",
    expiration: day,
    spot_price: 600,
    calls: [call],
    puts: [],
    contracts: [call],
    source_mode: "historical",
    snapshot_id: "yesterday",
    trade_date: day,
  };
  it("无快照、缺时间和不可核验的报价均按假设记录", () => {
    const origin = labReference(chain);
    expect(origin).toEqual({ id: "yesterday", label: "历史快照 · 美东 " + day });
    for (const missing of [
      { snapshot_id: "" },
      { snapshot_id: " " },
      { trade_date: "2026-02-31" },
      { source_mode: "unverified" },
      { source_mode: "advanced_live" },
      { source_mode: "unavailable" },
    ]) {
      expect(labReference({ ...chain, ...missing })).toBeUndefined();
      const [leg] = labPreset("SINGLE", "SPY", 600, day, { ...chain, ...missing });
      expect(legBasis(leg)).toBe("假设参数");
    }
    expect(
      labReference({
        ...chain,
        source_mode: "advanced_live",
        is_delayed: false,
        as_of: "2026-12-11T15:12:33Z",
      })
    ).toEqual({ id: "yesterday", label: "当时报价 · 美东 2026-12-11 10:12:33" });
  });
  it("相同金额无法替代同一份快照，比较必须同时匹配合约、取价和来源", () => {
    const [leg] = labPreset("SINGLE", "SPY", 600, day, chain);
    expect(leg.assumed).toBeFalsy();
    const p = {
      name: "评估",
      symbol: "SPY",
      price: 600,
      day,
      source: "历史快照",
      chain,
      legs: [leg],
      valid: true,
      shift: 0,
      iv: 0,
      days: 0,
    };
    const prior = pinCandidate(p);
    expect(prior.candidates[0].legs[0].basis).toBe("chain");
    for (const change of [
      { chain: { ...chain, snapshot_id: "new" } },
      { chain: { ...chain, source_mode: "unverified" } },
      { legs: [{ ...leg, entry_price: 1.26 }] },
      { legs: [{ ...leg, iv: 0.22 }] },
      { legs: [{ ...leg, reference: undefined }] },
    ]) {
      expect(pinCandidate({ ...p, ...change }, prior).candidates[1].legs[0].basis).toBe("assumed");
    }
  });
});
